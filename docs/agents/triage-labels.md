# Triage Labels

The engineering skills speak in terms of five canonical triage roles. This file
maps those roles to the label strings this repo's local tracker uses.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this ticket |
| `needs-info`               | `needs-info`         | Waiting on the operator for information  |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

`done` records a completed ticket. [The tracker check](../../tests/test_doc_links.py)
validates its acceptance checklist.
