# 02: Require reviewed Windows skill locks

**What to build:** A Windows remote skill fetch stops before fetching when a selected skill lacks a valid matching lock, while the explicit offline library remains usable.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] Missing, empty, malformed, and mismatched selected lock entries fail before remote fetch.
- [x] Valid locked remote sources and the explicit offline-library override work.
- [x] Behavior tests cover success and failure without relying on live downloads.

## Verification

Passed on 2026-12-07: `tests/test_skill_copy_roots.py` (Unix copy roots, 8 tests) and the Windows boundary tests under PowerShell 7.7.0 on Linux (`DOTFILES_TEST_POWERSHELL`): generated-skill collision/adoption/refresh, skill-lock gate, skill collisions, dangling-link and unsafe-parent cases (11 tests).
