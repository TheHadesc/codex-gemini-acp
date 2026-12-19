---
name: gemini-acp
description: Use when the user requests Neon, Hydrogen, Helium, Claude Sonnet 5.5 or Claude Opus 5.5 agents, including "neon ajanı yolla" and "2 tane Gemini 4 Neon'la çalış", "Helium ajanı yolla", or continues a task with those workers already assigned. Run Gemini and Claude models via Antigravity ACP. Exclude unrelated uses such as Neon databases.
---

Neon, Hydrogen, Helium, Sonnet 5.5 and Opus 5.5 are external model selections. Call scripts/ask.py directly, never spawn_agent with a matching nickname. If ACP fails, report it and do not substitute a Codex agent. Confirm the requested model ID, ACP session ID, zero exit code and completed reply before reporting success.

For code review, inspect relevant diffs locally and send only the authorized excerpts via UTF-8 stdin without --workspace. Ask for findings with file names, line numbers and evidence. Keep the project unchanged.

Codex owns planning, integration, verification and communication. A single request to work with these agents authorizes their coordination through completion of that task. Honor the requested model and worker count. For two Neon workers, open two distinct Neon ACP sessions alongside Codex. Use Medium effort for every Neon, Hydrogen, Helium, Sonnet and Opus worker, including resumed sessions. Default to Neon Medium when the model is unspecified.

Assign work, read each result, and send follow-ups as needed without waiting for the user to repeat the delegation request. Resume the same worker for clarification, missing tests, or fixes. Use the workers' findings to guide integration and verification, and keep the user informed of meaningful progress or blockers. Do not exceed the requested worker count. Stop delegating when the task is complete or the user cancels or changes the assignment. An unrelated new task needs its own delegation request.

For implementation requests, inspect project instructions and baseline changes first. Give each worker a concrete objective, exclusive file ownership, interfaces, constraints and acceptance tests. Use the smallest authorized workspace. Workers can read project data and edit directly under accept-edits. Scope instructions are not filesystem isolation. Exclude secrets and private material outside the task. Use a clean scoped copy when isolation is needed.

Run the installed helper with PowerShell, replacing the sample paths and tasks.

```powershell
$ask = "$HOME\.codex\skills\gemini-acp\scripts\ask.py"
python $ask neon --workspace (Get-Location).Path --allow-command 'python check.py' 'Implement double in demo.py only. Run python check.py.'
python $ask hydrogen 'Review this algorithm for edge cases ...'
python $ask helium --effort medium 'Review this algorithm for edge cases ...'
python $ask sonnet 'Review this algorithm for edge cases ...'
python $ask opus 'Review this algorithm for edge cases ...'
python $ask hydrogen --resume '<session-id from stderr>' 'Expand on your second finding using the previous context.'
```

Without --workspace the helper uses a temporary directory for advice and declines permission requests. Save the model, effort, workspace and session ID from each assignment in your working context. For follow-ups, use --resume with the ID from that assignment, the same model and workspace option, at Medium effort. Pass a new task and only the commands authorized for that turn. Resume completed turns one at a time within the same assignment. If the session cannot be resumed, report it and start a fresh session with a concise handoff when useful.

The helper uses Medium for all five models. Antigravity IDs are gemini-4-neon-medium, gemini-4-hydrogen-medium, gemini-helium-medium, claude-sonnet-5-5-medium and claude-opus-5-5-medium. You can omit --effort or pass --effort medium. Optional --timeout seconds (default 1200). Pipe UTF-8 text on stdin for multiline tasks.

Only preauthorize reviewed, task-specific commands in trusted projects. Repeat --allow-command per exact command. It approves a matching ACP request once. Existing agy settings can permit actions without prompting. Never bypass permission checks. Run sensitive or uncertain tests locally after review.

Start independent workers concurrently in separate processes and continue your own disjoint work. Avoid shared generated outputs. Serialize overlapping changes. Stderr streams the model, session ID, workspace tool statuses, permission decisions and final stop reason. Stdout contains the completed reply. Use the tool statuses for progress and the actual diff and test output for verification. After a denial, timeout or empty response, inspect partial edits before deciding whether to retry with a narrower task or finish locally. Never blindly replay edits.

Check actual diffs including new files against the baseline, preserve user changes, integrate and independently run relevant tests. Report results, material worker failures and remaining limitations concisely in the user's language.
