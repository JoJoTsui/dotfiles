# Skill review

Review the [catalog](../deployment/skills.tsv) against a library containing
the changed skill. For selection, recovery and refresh, see the
[payload guide](AGENT_PAYLOAD.md).

## The per-client matrix

Run `python3 deployment/update_skills.py review` to inspect
[client discovery](../deployment/agent-payload/skill-clients.tsv).
Resolve duplicate names under device-owned discovery roots on the device.

Review generated Herdr instructions against the installed binary.

## The selection rules

Use the [selection tests](../tests/test_skill_selection.py) to check defaults,
tags, individual names and pruning. Each [catalog](../deployment/skills.tsv) row
also carries an `enabled` switch. Turning a skill off keeps its row but skips
deployment, fetch, refresh, and its bundled CLI updates. Choose
`lark-openapi-explorer` for raw OpenAPI exploration and `lark-meeting` for
records and minutes.
Install the upstream plugin for `academic-pipeline` and its shared handoff
schemas, commands and hooks.

Choose `reflect` for writes to Cursor skill directories and `make-bot-ui`
when a Grok Bot client provides the `update_state` webhook tool.

Review [pstack overlays](../deployment/skill-overlays) against the target
client's available agent types and supervision mechanism.
Claude Code failed to register the scoped TypeScript user skill.

### Optional workflows

| Skills | Reason for opt-in |
| --- | --- |
| `grill-me` | Compatibility wrapper for `grilling` used by `ask-matt` |
| `migrate-to-shoehorn`, `scaffold-exercises`, `setup-pre-commit`, `setup-ts-deep-modules`, `git-guardrails-claude-code` | Specialist TypeScript, course, or setup tasks |
| `chief-of-staff`, `claude-handoff`, `loop-me` | In-progress orchestration outside the daily workflow |
| `writing-fragments`, `writing-shape`, `writing-beats` | Separate writing workshop stages |
| `lean-build`, `surgical-patch`, `verify-and-stop` | Overlap with the shared completion and scope rules |
| `archify-figures` | Large renderer for presentation and journal figures |

## The ownership rules

Follow [ADR 0013](adr/0013-single-owner-skill-library.md) and the
[device ownership rules](AGENT_PAYLOAD.md#ownership-and-recovery).
Keep pinned upstream files intact. For client adaptations, review the
[layout](../deployment/skill-layouts.tsv) and any
[offline check](../deployment/skill-smoke.tsv) against the staged package.

## The review checklist

- Does the description identify when to invoke the skill?
- Can callers load the references on demand and derive routine steps from code?
- Which workflow would lose coverage if the skill left the profile?
- Does the workflow apply across devices, or belong to one project or account?

## The budget and the ratchet

Set `library` to the changed package's parent directory and run
`python3 deployment/update_skills.py check --library "$library"` for the
[current limits and measurements](../deployment/skill_review.py).
Record a [reviewed exception](../deployment/skill-budget-exceptions.tsv) only
when the workflow justifies the extra context. Review exceptions for opt-in
skills against a library that includes them.

## Migrating a pre-inventory device

Review unrecorded directories before the first apply and back up local edits.
Allow bootstrap to adopt a matching copy only if you accept future pruning on
deselection.
