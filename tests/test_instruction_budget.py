"""Byte budgets for the two always-loaded instruction files."""
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]

BUDGETS = {
    "AGENTS.md": 3_500,
    "deployment/agent-payload/AGENTS.md": 9_600,
}


class InstructionBudgetTests(unittest.TestCase):
    def test_always_loaded_instruction_files_stay_within_budget(self):
        for relative, cap in BUDGETS.items():
            with self.subTest(file=relative):
                size = (SOURCE / relative).stat().st_size
                self.assertLessEqual(
                    size, cap,
                    f"{relative} is {size} bytes (budget {cap}); move restated "
                    f"rules into tests/catalogs and shrink the prose to a pointer")


if __name__ == "__main__":
    unittest.main()
