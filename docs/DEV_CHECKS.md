# Development checks

Run `dotfiles-dev-check` at the project root. With no arguments it lists
available tools and marks missing ones. `status` and `--plan` only resolve
paths. They never start project tools or install packages.

Read `~/.agents/ENGINEERING.md` for Python typing, uv and Pixi environment
selection, PyO3 and maturin, Rust extension builds, long-running jobs, memory
limits and CI reporting rules.

```bash
dotfiles-dev-check
dotfiles-dev-check status python
dotfiles-dev-check --plan rust .
dotfiles-dev-check python src tests
dotfiles-dev-check rust .
dotfiles-dev-check github-actions
dotfiles-dev-check shell scripts/bootstrap.sh
dotfiles-dev-check nu config.nu
dotfiles-dev-check javascript scripts/check.mjs
```

Select a language to run checks in a trusted project. The first failing command
stops the run and returns its exit code. A missing launcher returns 127 for
a named check or `status LANGUAGE`. Bare `status` reports optional gaps without
failing. The inventory checks executable paths only. Rustup proxies can exist
before the corresponding compiler or component is installed.

| Target | Checks and scope |
| --- | --- |
| `python [PATH ...]` | [Ruff lint](https://docs.astral.sh/ruff/linter/), [format check](https://docs.astral.sh/ruff/formatter/) and [ty](https://docs.astral.sh/ty/). Defaults to the current directory. Honors project configuration with automatic fixes disabled. For a Git worktree, prefers the main worktree's uv-managed `.venv` and passes its interpreter environment to ty. Follow `~/.agents/ENGINEERING.md` to run missing project binaries through Pixi. |
| `rust [WORKSPACE]` | [rustfmt](https://github.com/rust-lang/rustfmt) checks all packages, then Cargo checks and tests all workspace targets with the existing lockfile and offline dependencies. [Clippy](https://doc.rust-lang.org/stable/clippy/usage.html) runs with warnings denied. Run in a directory with `Cargo.toml` or pass that directory. If Pixi owns the toolchain, run this command through the project's Pixi manifest. |
| `shell FILE ...` | [ShellCheck](https://github.com/koalaman/shellcheck) and [shfmt](https://github.com/mvdan/sh) in diff mode for POSIX shell and Bash files. Use the intended shebang. For Bash 3.2 compatibility, also exercise the script under that interpreter. |
| `nu FILE ...` | [nu-check](https://www.nushell.sh/commands/docs/nu-check.html) in a clean Nu process. Check modules separately with `nu-check --as-module`. |
| `javascript FILE ...` | [Bun syntax check](https://bun.com/docs/cli/build) with `--no-bundle --target=bun` per file, which parses without executing. Keep the project's existing formatter and linter. |
| `github-actions [FILE ...]` | [actionlint](https://github.com/rhysd/actionlint) checks all workflows by default, or the selected workflow files. |

These checks leave the input files in place. Cargo can compile build scripts,
procedural macros and tests, and write build artifacts. Cargo's offline mode
only governs Cargo's own network use. The checker never installs a toolchain or
fetches dependencies.

## Workflow audits in Linux CI

On version tags and manual runs, [Linux CI](../.github/workflows/linux.yml)
runs actionlint, then audits workflow permissions with
[zizmor](https://docs.zizmor.sh/audits/#excessive-permissions). CI installs
zizmor in its own Pixi environment. Bootstrap leaves it out of user homes.
The job first verifies that the audit rejects a temporary workflow with
`permissions: write-all`. It then runs this check on the repository.

```bash
zizmor --offline --strict-collection --no-config --no-progress --format json \
  --persona pedantic --min-severity high .github/workflows/*.yml
```

The pedantic persona catches overly broad permissions. High-severity findings
or invalid workflow inputs fail the check. Offline mode omits online rules.

## Add only missing tools

Ruff, ty, maturin, actionlint, Bun, ShellCheck and shfmt belong to the
[common catalog](../deployment/common-tools.tsv) on their declared targets.
Linux, WSL and macOS include both commands for `dotfiles-dev-check shell`.
Keep device overrides and project pins. The Python launcher uses the standard
library. On native Windows, invoke the extensionless launcher through Python
when the launcher has been copied to the home.

Rustup and a Rust toolchain have separate owners. In the project directory,
inspect the selected toolchain and its components before making changes.

```bash
RUSTUP_AUTO_INSTALL=0 rustup show active-toolchain
RUSTUP_AUTO_INSTALL=0 rustup component list --installed --toolchain stable
```

Replace `stable` with the project's selected toolchain. If it is already
installed, request only [missing components](https://rust-lang.github.io/rustup/concepts/components.html)
when authorized. For a stable toolchain, use
`rustup component add --toolchain stable rustfmt clippy rust-analyzer`
with just the missing components. The editor uses rust-analyzer. It is an
editor component and is intentionally not a required runtime dependency of the
Rust build check.
Keep the current default unchanged. The checker disables
[automatic toolchain installation](https://rust-lang.github.io/rustup/environment-variables.html).
If a lockfile or cached dependency is missing, use the project's approved
dependency setup separately before retrying.

## Other project stacks

Use the project's own commands and versions first. Avoid adding a second
toolchain for a single check.

| Project | First checks |
| --- | --- |
| TypeScript | Run the installed [TypeScript compiler](https://www.typescriptlang.org/tsconfig/noEmit.html) with `--noEmit` and the project configuration. |
| Go | [gofmt](https://pkg.go.dev/cmd/gofmt) with `-l` lists files needing formatting. Run [go vet](https://pkg.go.dev/cmd/vet) on the selected packages. |
| C or C++ | Use the project's clang-format style and [clang-tidy](https://clang.llvm.org/extra/clang-tidy/) with its compilation database. |
| R | Use `Rscript --vanilla -e 'invisible(parse(file="analysis.R"))'` for a [syntax check](https://stat.ethz.ch/R-manual/R-devel/library/base/html/parse.html). Run the project's lintr and testthat checks separately. |
| GitHub Actions | Use `dotfiles-dev-check github-actions` for workflow YAML. |
