# 09: Hermetic Magpie tests and simulated-home apply

**What to build:** Finish `tests/test_magpie.py` with a fake `magpie` binary on PATH and a fake `$HOME`:

- A recorder that appends every argv and serves canned `status --json`, `accounts codex --json`, `provider <id>`, `group <id>`, `settings get proxy`, and `/v1/models`.
- Apply-order assertion: proxy → providers (catalog order) → model resolution → groups → `magpie pi` → `magpie dsh` → state.
- Forbidden-command assertion: no `codex`, no `claude`, no `accounts add`, no `accounts import`.
- Missing required credential aborts; missing optional provider warns.
- Missing required model fails with the live list; a `?` candidate is skipped.
- Second apply writes nothing (state mtime and file list unchanged).
- Codex config changed mid-apply aborts and keeps the backup.
- Non-macOS apply reports the skip; `--apply-only`/`--agents-only` skip.
- Backups are 0600 and pruned to ten.

Update `tests/test_agents.py`, `tests/test_agent_catalog.py`, `tests/test_common_providers.py`, `tests/test_deployment.py`, and `tests/test_proxy.py` where the new action, agent rows, or plan field change their expectations.

**Blocked by:** 02, 03, 04, 05, 06, 07, 08.

**Status:** done

- [x] `python3 -m unittest tests.test_magpie -v` passes without network or a real Magpie.
- [x] The existing suites pass on macOS, or the known host-scope failures are named in the ticket comment.
- [x] No test reads the real `~/.config/magpie`, `~/.codex` or `~/.dsh`.
- [x] A simulated-home apply creates only files under the simulated home.

## Comments

The [Magpie fixtures](../../../tests/test_magpie.py) use a recorded fake
command, a loopback model list, and disposable homes. The requirements above
record the original scope. Current platform support and client ownership
are described in [the Magpie guide](../../../docs/MAGPIE.md).

The full suite at this macOS checkpoint:

- `DOTFILES_TEST_CHEZMOI=$(command -v chezmoi) python3 -m unittest discover -s tests -v`
  — 669 tests, 28 failures and 14 errors. Every one of them is a host-scope
  failure on macOS: the local-history, legacy-shell, legacy-history, and
  host-up suites expect GNU `stat` and a Linux daemon stack, the agent
  integration suite expects GNU `stat`, the worktrunk plugin suite and the
  Windows and simulated-home checks in `test_deployment.py` fail the same way
  on `main`, and `test_macos.py` fails its Windows cell.
- The same run on `main` in a worktree of this repository ran 596 tests and
  produced the same 42 failures and errors. The branch adds 73 tests and no
  new failure: the five that the new agents and the gateway moved were fixed
  in `tests/test_version_updates.py` and `tests/test_deployment.py`, and one
  worktrunk test flaps between an error and a failure on both branches.
- `python3 -m unittest test_magpie -v` — 70 tests, all pass, without network
  access and without a real Magpie.
- The simulated-home applies from `AGENTS.md` (`--class t9k --apply-only` and
  `--class linux --apply-only`) succeed and print the skip reason; a
  simulated macOS apply places the engine, the catalogs, and the two
  commands under the simulated home only.

Final state: `python3 -m unittest tests.test_magpie -v` ran 71 tests, all
passing. The macOS-only assertions in `test_deployment`, `test_agent_payload`,
and `test_windows_deployment` were corrected after the platform branch was
added; the two remaining `test_deployment` failures (privileged options on a
simulated home and a native Windows plan) reproduce identically on `main` in a
detached worktree on this macOS host, so they are host scope, not a
regression.

Follow-up after the live run: 72 `test_magpie` tests pass. The nested
`group/chatgpt` reference, the numbered live-group parser, `chatgpt
listed=yes`, the provider status for an already-present provider, the
platform-conditional policy loop, and the path-preserving backup were all
covered. The t9k final simulated apply renders no gateway values and exits 0.
