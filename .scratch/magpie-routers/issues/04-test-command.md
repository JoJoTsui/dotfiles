# 04: dotfiles-magpie test by model role

Add `test [role…]` to `dotfiles-magpie` so operators can probe the model a
router actually serves. The original OpenCode Go provider check reached a
Gemini endpoint outside the selected route. The [gateway guide](../../../docs/MAGPIE.md)
and [fixture tests](../../../tests/test_magpie.py) describe the current command.

**Blocked by:** 01.

**Status:** done

- [x] `dotfiles-magpie test conductor.deepseek` sends
      `opencode-go/deepseek-v4.1-flash` and reports ok.
- [x] A missing role or a role with no live candidate fails by name.
- [x] The command never calls `magpie provider test`.
- [x] `docs/MAGPIE.md` describes the command and its small token cost.
- [x] A fake completion endpoint test covers ok, error and an unknown role.

## Original verification

```
bash /tmp/test-check.sh          # the engine probe against the live gateway
role|model|state|detail
conductor.deepseek|opencode-go/deepseek-v4.1-flash|ok|53708
exit=0

DOTFILES_TEST_CHEZMOI=$(command -v chezmoi) python3 -m unittest tests.test_magpie
Ran 102 tests ... OK

simulated t9k and linux applies: exit 0
```
