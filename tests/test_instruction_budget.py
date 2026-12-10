"""Byte budgets for the two always-loaded instruction files.

The 2026-12-10 instruction audit (`.scratch/instruction-audit-2026-12-10/`)
measured that root AGENTS.md (42,234 bytes) and the payload AGENTS.md
(16,960 bytes) mostly restated mechanisms already enforced by catalogs and
tests, and a 3x3 ablation found no measurable advantage for the larger text
sets on code-discoverable conventions. Budgets here cap regrowth; when a cap
must rise, the ablation's standard applies: show the added prose earns its
context, or move the rule into a test instead.
"""
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]

# Post-prune sizes measured 2026-12-10 are ~13k (root) and ~10k (payload);
# caps leave headroom for genuine additions without reopening the bloat.
BUDGETS = {
    "AGENTS.md": 20_000,
    "deployment/agent-payload/AGENTS.md": 13_000,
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
