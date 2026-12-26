---
name: ego-lite
description: Use only when the user explicitly requests Ego Lite on Windows or macOS. Check setup or carry out the requested browser task.
---

# Ego Lite

Run `dotfiles-ego-lite status` on the user's desktop. For a setup check,
report the result and stop. If the app or its CLI is missing, identify
which one and stop. The user completes onboarding, chooses whether to
import data and signs in. A new terminal can find `ego-browser` after setup.

For browser work, run `dotfiles-ego-lite guide`. It runs the bundled
`ego-browser skill` for that GUI version. Stop if the guide is unavailable.
Use the bundled helper path from `status` if PATH points elsewhere. Work in
a task Space and verify the result there. Only select a profile when the
user names it.

Spaces can share signed-in sessions with personal tabs. Stay within the
authorized task. Before clearing any site data, read the
[storage guide](references/clearing-state.md) and confirm the affected
site with the user. Avoid profile-wide clears.
