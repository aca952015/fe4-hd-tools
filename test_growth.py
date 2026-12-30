import copy
import unittest
from unittest.mock import Mock

import growth
from tools.growth import original


class GrowthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = growth.read(growth.REF)
        cls.bloods = [dict(id=f"blood_{row['id']:02x}", growth=dict(zip(growth.STATS, row["growth"])))
                      for row in cls.baseline["bloods"]]
        cls.cases = growth.reference(cls.baseline, cls.bloods)

    def test_hp_and_threshold(self):
        self.assertEqual(self.cases[1, 0]["personal"][0], 70)
        self.assertEqual(self.cases[1, 0]["total"][0], 110)
        self.assertEqual(self.baseline["rolls"]["110"], [2] * 10 + [1] * 90)

    def test_birth_is_separate(self):
        self.assertEqual(self.cases[25, 1]["preTotal"][0], 150)
        self.assertEqual(self.cases[25, 1]["total"][0], 140)
        self.assertEqual(self.cases[52, 12]["preBlood"], 3 << 20)
        self.assertEqual(growth.normalized(self.cases[52, 12]["blood"]), 2 << 20)
        self.assertEqual(growth.grade(self.cases[52, 12]["blood"], 10), 2)

    def test_missing_template(self):
        bad = copy.deepcopy(self.baseline)
        bad["cases"][0] = bad["cases"][-1]
        with self.assertRaisesRegex(ValueError, "99 static"):
            growth.reference(bad, self.bloods)

    def test_edited_lineage(self):
        corrupted = copy.deepcopy(self.bloods)
        corrupted[0]["growth"]["hp"] = 40
        with self.assertRaisesRegex(ValueError, "Bloodline rates"):
            growth.reference(self.baseline, corrupted)

    def test_missing_roll(self):
        bad = copy.deepcopy(self.baseline)
        bad["rolls"]["110"].pop()
        with self.assertRaisesRegex(ValueError, "roll coverage"):
            growth.reference(bad, self.bloods)

    def test_roll_order_matters(self):
        order = copy.deepcopy(self.baseline["rolls"])
        order["110"].reverse()
        with self.assertRaisesRegex(ValueError, "level-up roll"):
            growth.compare(self.baseline, self.bloods, dict(failures=0, observed=order))

    def test_diagnostic_fit_and_end(self):
        result = Mock(return_value=bytes(0x20000))
        original.rolls(result, 110)
        stub, = result.call_args.args
        self.assertLessEqual(len(stub), 0x900)
        self.assertTrue(stub.endswith(bytes.fromhex("a9 a5 5a 8d 00 15 80 fe")))

    def test_rom_mismatch_rejected_before_loading_core(self):
        with self.assertRaisesRegex(ValueError, "4 MiB"):
            original.execute(None, growth.REF, None)


if __name__ == "__main__":
    unittest.main()
