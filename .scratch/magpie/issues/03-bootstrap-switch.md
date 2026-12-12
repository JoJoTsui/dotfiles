# 03: Bootstrap switch and action wiring

**Initial scope:** Add the gateway switch and expose its decision in the public plan.
The [stage catalog](../../../deployment/stages.tsv) owns order and routing.
The [Magpie guide](../../../docs/MAGPIE.md) covers current platform support.

**Blocked by:** 02.

**Status:** done

- [x] `bash bootstrap.sh --plan` on macOS contains `"magpie": true` and the `magpie-apply` action.
- [x] `--no-magpie` and `DOTFILES_MAGPIE=false` remove both, and the run says why.
- [x] A Linux plan reports `"magpie": false` with no action and no failure.
- [x] `deploy_proxy_policy_complete` passes with the new row.
- [x] Existing bootstrap/plan tests pass.

## Comments

Verification at the initial macOS rollout:

- `bash -n bootstrap.sh` — passes.
- `python3 -m unittest test_magpie -v` — 23 tests, all pass. The switch tests
  read the plan on macOS and Linux, with the flag and with the environment
  variable, and a Linux `--apply-only` apply reports the skip.
- `python3 -m unittest test_proxy` — passes, including the check that every
  `run_step` in `bootstrap.sh` has a proxy policy row.
- `python3 -m unittest test_deployment` — 2 failures, both pre-existing on
  this macOS host and unchanged by this work: the Windows ARM matrix is
  reported before the native-Windows message, and the simulated-home check
  reports the native-platform mismatch before the account-home message. They
  fail the same way on `main`.
- The simulated-home apply from `AGENTS.md` (`--class t9k --apply-only`)
  succeeds and prints `dotfiles: magpie: skipped; --apply-only applies files
  without the gateway`.
