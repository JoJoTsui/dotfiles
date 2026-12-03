# Stage contract review

Candidate: `6ef7819`. The ticket branch is `deployment-overhaul-stage-plan` and the integration branch is `deployment-overhaul`.

## Standards

- Bash validates the table up front, opens it again for stage selection, and opens it again for each network choice. The dispatcher should use the validated stage identifiers, functions, and network modes. An isolated stub changed the skills network class to an invalid value after preflight. Execution succeeded and the stage used the direct route.
- The two readers accept different inputs. Bash accepted an extra trailing delimiter after a populated reason. PowerShell accepted uppercase policy keys and a signed order. Both accepted a trailing empty fact. Use one strict grammar and reject all malformed cases before preparation.

## Spec

- Both plans succeeded after their manager row was removed. Assigning that row to the Windows adapter silently removed it from Bash. The Windows adapter also accepted a comment-only table. In a separate PowerShell `-ApplyOnly` simulation with the source row removed, the target directory was created and the command returned success without rendering the Nushell config. Every adapter's handler set needs complete row coverage during preflight.
- Preserve the native distinction in documentation. The Windows adapter has no temporary deployment proxy, and source application can fetch skills. The shared network field describes the Unix dispatcher’s routing behavior.

## Verification

- Baseline `ee21ae6` passed 25 deployment tests, seven Windows plan tests on Linux PowerShell 7.5.13, 19 Herdr/Codex fixture tests, and 112 public plans across 14 cells with zero plan skips.
- The candidate passed 20 stage tests, 13 proxy tests, 112 public plans across 14 cells, source application of both simulated legacy profiles, and standalone Nushell startup in both homes. The independent malformed/incomplete catalog cases above reproduced on the candidate.
- Native Windows PowerShell 5.1, native macOS including Bash 3.2, and native WSL execution remain unverified. Portable PowerShell proves that adapter's simulated planning and configuration paths.
- Pi has the findings for a focused fix pass. Keep the ticket open until the regressions and relevant gates pass on the fixed revision.

## Resolution

- Both adapters reject missing or reassigned handler rows, malformed tokens, orders beyond the shared numeric limit, and valid rows that filter out a stage required by the selected operation.
- The independent catalog mutation fixture kept the validated proxy route after the on-disk policy changed during dispatch.
- The final code through `ee05f30` passed 26 stage tests and 112 plans over 14 portable cells with 70 bundle outcomes and zero skips. Both simulated Linux profiles applied and their rendered Nushell started. Bash syntax, ShellCheck warnings, and whitespace checks passed.
- Earlier fix iterations passed 25 public Bash deployment tests, seven Windows plan tests on Linux PowerShell, and 11 focused proxy tests.
- Merged locally at `49749c4`. Native Windows PowerShell 5.1, macOS Bash 3.2, native WSL, and abnormal host reboot remain unverified.
