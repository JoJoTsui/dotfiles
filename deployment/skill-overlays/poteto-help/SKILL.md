---
name: poteto-help
description: Answer questions about pstack setup, starting a task, and choosing an available skill or playbook. Use for /poteto-help.
disable-model-invocation: true
---

# Poteto help

Answer the help question directly. Offer one adapted prompt when useful. For a
request to do the work, load [poteto-mode](../poteto-mode/SKILL.md).

- **Setup and model roles.** [Setup pstack](../setup-pstack/SKILL.md) explains
  declared routes, live verification, and the fallback for the current client.
- **Start a task.** Give `/poteto-mode` a goal and an observable completion
  check. The mode lists its playbooks, principles, and authoring and evaluation
  workflows.
- **Choose a skill.** Read the candidate's installed `SKILL.md`. In the dotfiles
  checkout, `python3 deployment/update_skills.py review --report` estimates
  coverage from one library. Check the client's own discovery output and
  `~/.agents/CLIENTS.md`. Use `DOTFILES_SKILLS` only for catalog skills or tags.
  For Polars, Perspective and Xberg read `~/.agents/ENGINEERING.md`.
- **Troubleshoot a run.** Start from the failing check or the observed result.
  For routing issues, check the active client's wiring through setup-pstack.
