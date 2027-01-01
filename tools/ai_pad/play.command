#!/bin/sh
# Run from Finder or a terminal. The project and Godot install can contain spaces.
set -eu
cd "$(dirname "$0")/../.."
if ! test -f ai_pad.py || ! test -f tools/ai_pad/route/index.json; then
    echo "请在完整的 fe4-hd-tools 仓库中启动。"
    exit 1
fi
if test -n "${GODOT_BIN:-}"; then
    engine="$GODOT_BIN"
elif command -v godot >/dev/null 2>&1; then
    engine=godot
elif test -x /Applications/Godot.app/Contents/MacOS/Godot; then
    engine=/Applications/Godot.app/Contents/MacOS/Godot
elif test -x "$HOME/Applications/Godot.app/Contents/MacOS/Godot"; then
    engine="$HOME/Applications/Godot.app/Contents/MacOS/Godot"
else
    echo "未找到 Godot 4.8。可用 GODOT_BIN 指定可执行文件。"
    exit 1
fi
if test "$#" -eq 0; then
    printf '%s\n' 'FE4-HD   AI 自主通关   ·   扩展模式' '' \
        '游玩顺序    00  01  02  03  04  05  g1  06  g2  07  g3  08  09  10  11' \
        '00 序章    g1、g2、g3 外传    11 终章    all 连续通关' \
        'F7 显示或隐藏手柄    F8 暂停或继续    F10 退出' ''
    while :; do
        printf '输入章节编号，直接回车从序章单章开始  '
        IFS= read -r chapter || exit 1
        case "$chapter" in
            '') set -- --only=00; break ;;
            [0-9]) set -- "--only=0$chapter"; break ;;
            0[0-9]|10|11|g[1-3]) set -- "--only=$chapter"; break ;;
            all|ALL) break ;;
            *) printf '%s\n' '请输入上面的章节编号或 all。' ;;
        esac
    done
fi
exec python3 ai_pad.py play --godot "$engine" "$@"
