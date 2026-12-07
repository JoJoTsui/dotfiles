# Ticket 09 verification

Date: 2026-12-07, Linux x86-64 host.

## Synthetic Magpie suite

Command:

```bash
python3 -m unittest discover -s tests -p 'test_magpie.py' \
  -k 'codex_profile' -k 'hard_linked_codex' -k 'linked_codex'
```

Result: `Ran 24 tests ... OK`.

These cover the linked Codex parent, a hard-linked profile, a hard-linked
catalog, a private profile on creation, the base configuration and auth
digests, interruption retry, drift repair, status, and exact selection
exclusion.

## Pinned real CLI, fresh synthetic CODEX_HOME

The installed catalog-pinned CLI is `codex-cli 0.174.0`. A fresh temporary
`CODEX_HOME` held a fake `magpie.config.toml` and a fake catalog; the provider
pointed at `http://127.0.0.1:9/v1`, so no live gateway was reachable.

Malformed profile:

```bash
printf 'this is not toml\n' > "$tmp/magpie.config.toml"
CODEX_HOME="$tmp" codex -p magpie debug prompt-input
```

Result: exit 1, `TOML parse error at line 1, column 6`.

Valid profile:

```toml
model_provider = "magpie"
model = "group/openai-stack"
[model_providers.magpie]
name = "Magpie"
base_url = "http://127.0.0.1:9/v1"
```

```bash
CODEX_HOME="$tmp" codex -p magpie debug prompt-input
```

Result: exit 0. The temporary CODEX_HOME afterwards held only the profile,
the catalog, and Codex's own `installation_id`/`.sandbox_migration`; no
`config.toml` was created or changed by loading the profile.
