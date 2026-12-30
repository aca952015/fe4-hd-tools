/* Object/log observer for the pinned local Snes9x core. Only dispatch
 * entries for the measured addresses are observed. The original opcode
 * still runs once, with its original register state. */
#include <stdint.h>
#include <string.h>

typedef void (*Operation)(void);
typedef struct {
    uint32_t address;
    uint16_t a, x, y, bank, screen_x, screen_y, attributes;
    uint8_t layout, damage;
    uint16_t script, command;
} Event;

static uint8_t *regs, *memory;
static Operation original[6][256], *tables[6];
static uint8_t observe[0x20000];
static Event events[2048];
static unsigned count;
static int overflow;

static uint16_t word(const uint8_t *buffer, unsigned index) {
    return buffer[index] | (uint16_t)(buffer[index + 1] << 8);
}

static inline void record(void) {
    uint32_t pc = (regs[18] << 16) | (uint16_t)(word(regs, 16) - 1);
    if (pc < 0x950000 || pc >= 0x970000 || !observe[pc - 0x950000])
        return;
    if (count == sizeof(events)/sizeof(events[0])) {
        overflow = 1;
        return;
    }
    uint16_t x = word(regs, 10);
    events[count++] = (Event){
        pc, word(regs, 4), x, word(regs, 12), regs[0],
        word(memory, 0), word(memory, 2), word(memory, 12),
        memory[0xb1d + x], memory[0xae7], word(memory, 0xb21 + x),
        word(memory, word(memory, 0xae1))
    };
}

#include "observed_ops.inc"

Event *attach(uint8_t *registers, uint8_t *ram, Operation **ops) {
    regs = registers;
    memory = ram;
    for (unsigned i = 0; i < 6; ++i) {
        tables[i] = ops[i];
        memcpy(original[i], ops[i], sizeof(original[i]));
    }
    return events;
}

void monitor(unsigned address, unsigned opcode) {
    if (address < 0x950000 || address >= 0x970000 || opcode > 255)
        return;
    observe[address - 0x950000] = 1;
    for (unsigned i = 0; i < 6; ++i)
        tables[i][opcode] = wrappers[i][opcode];
}

void detach(void) {
    memset(observe, 0, sizeof(observe));
    for (unsigned i = 0; i < 6; ++i)
        memcpy(tables[i], original[i], sizeof(original[i]));
}

int consume(void) {
    int size = overflow ? -1 : (int)count;
    count = overflow = 0;
    return size;
}
