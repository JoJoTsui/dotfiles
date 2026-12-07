# 03: Preserve Windows skill collisions during preflight

**What to build:** Windows skill preflight allows the copy adapter to preserve and report safe device collisions without traversing links or modifying their targets.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] Selected skill file, directory, and link collisions are preserved and reported with an offline library and fetched library.
- [x] Unsafe parent paths and write-through attempts still fail safely.
- [x] Behavior tests exercise the public deployment boundary.

## Verification

Passed on 2026-12-07: `tests/test_skill_copy_roots.py` (Unix copy roots, 8 tests) and the Windows boundary tests under PowerShell 7.7.0 on Linux (`DOTFILES_TEST_POWERSHELL`): generated-skill collision/adoption/refresh, skill-lock gate, skill collisions, dangling-link and unsafe-parent cases (11 tests).
