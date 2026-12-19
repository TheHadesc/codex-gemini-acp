---
name: gemini-acp
description: Use when the user requests Neon, Helium, Claude Sonnet 5.5 or Claude Opus 5.5 agents, including "neon ajanı yolla" and "2 tane Gemini 4 Neon'la çalış", "Helium ajanı yolla", or continues a task with those workers already assigned. Run Gemini and Claude models via Antigravity ACP. Exclude unrelated uses such as Neon databases.
---

Neon, Helium, Sonnet 5.5 and Opus 5.5 are external model selections. Call scripts/ask.py directly, never spawn_agent with a matching nickname. If ACP fails, report it and do not substitute a Codex agent. Confirm the requested model ID, ACP session ID, zero exit code and completed reply before reporting success.

For code review, automatically prepare a disposable workspace snapshot containing the authorized project files and current changes relevant to the review. Copy regular files only, exclude credentials, unrelated data and .git, and maintain relative paths. Use --review --workspace <snapshot> so the worker can navigate and search the code directly in ACP plan mode. Include the relevant diff, review scope and paths of known entry points in the task. The helper denies permission requests. If a worker attempts a shell-based directory search and stops, retry with the actual file paths and native file tools. A snapshot is necessary because plan mode and prompts do not provide OS-level filesystem isolation. Retain the snapshot for follow-ups, and verify findings against the original code. For small excerpt-only reviews, use stdin without --workspace.

Codex owns planning, integration, verification and communication. A single request to work with these agents authorizes their coordination through completion of that task. Honor the requested model and worker count. For two Neon workers, open two distinct Neon ACP sessions alongside Codex. Use Medium effort for every Neon, Helium, Sonnet and Opus worker, including resumed sessions. Default to Neon Medium when the model is unspecified.

Assign work, read each result, and send follow-ups as needed without waiting for the user to repeat the delegation request. Resume the same worker for clarification, missing tests, or fixes. Use the workers' findings to guide integration and verification, and keep the user informed of meaningful progress or blockers. Do not exceed the requested worker count. Stop delegating when the task is complete or the user cancels or changes the assignment. An unrelated new task needs its own delegation request.

For implementation requests, inspect project instructions and baseline changes first. Give each worker a concrete objective, exclusive file ownership, interfaces, constraints and acceptance tests. Use the smallest authorized workspace. Workers can read project data and edit directly under accept-edits. Scope instructions are not filesystem isolation. Exclude secrets and private material outside the task. Use a clean scoped copy when isolation is needed.

For parallel implementation in a Git repository, automatically create a separate worktree for each writing worker with `git worktree add --detach <path> HEAD`, under ~/.codex/worktrees/<unique-worker-name>/<repo>. Attach the checkout to the current Codex chat using the available worktree attachment tool. Record its base commit, path and assigned files. Never assume a HEAD checkout includes uncommitted changes. If an assignment needs dirty baseline changes, copy only the required authorized changes into that worktree and record them, or serialize the assignment in the original workspace. Avoid overlapping file ownership. Inspect each worker diff and new files, integrate only intended changes into the main checkout (check patches against the current state first), and test. After verifying integration, clean exactly the integrated changes from the disposable worker checkout, check its status and remove it using git worktree remove. Preserve unintegrated changes for recovery. For non-Git projects use isolated scoped copies or serialize conflicting edits.

Run the installed helper with PowerShell, replacing the sample paths and tasks.

```powershell
$ask = "$HOME\.codex\skills\gemini-acp\scripts\ask.py"
python $ask neon --workspace (Get-Location).Path --allow-command 'python check.py' 'Implement double in demo.py only. Run python check.py.'
python $ask helium --effort medium 'Review this algorithm for edge cases ...'
python $ask sonnet 'Review this algorithm for edge cases ...'
python $ask opus 'Review this algorithm for edge cases ...'
python $ask helium --resume '<session-id from stderr>' 'Expand on your second finding using the previous context.'
python $ask sonnet --review --workspace '<scoped-snapshot>' --report '<new-report.json>' 'Review the relevant code and find regressions.'
```

Without --workspace the helper uses a temporary directory for advice and declines permission requests. Save the model, effort, workspace and session ID from each assignment in your working context. For follow-ups, use --resume with the ID from that assignment, the same model and workspace option, at Medium effort. Pass a new task and only the commands authorized for that turn. Resume completed turns one at a time within the same assignment. If the session cannot be resumed, report it and start a fresh session with a concise handoff when useful.

The helper uses Medium for all four models. Antigravity IDs are gemini-4-neon-medium, gemini-helium-medium, claude-sonnet-5-5-medium and claude-opus-5-5-medium. You can omit --effort or pass --effort medium. Optional --timeout seconds (default 1200). Pipe UTF-8 text on stdin for multiline tasks.

Only preauthorize reviewed, task-specific commands in trusted projects. Repeat --allow-command per exact command. It approves a matching ACP request once. Existing agy settings can permit actions without prompting. Never bypass permission checks. Run sensitive or uncertain tests locally after review.

Start independent workers concurrently in separate processes and continue your own disjoint work. Avoid shared generated outputs. Serialize overlapping changes. Stderr streams the model, session ID, workspace tool statuses, permission decisions and final stop reason. Stdout contains the completed reply. Use the tool statuses for progress and the actual diff and test output for verification. After a denial, timeout or empty response, inspect partial edits before deciding whether to retry with a narrower task or finish locally. Never blindly replay edits.

Give each managed worker a unique initially absent --cancel-file and --report path in a local temporary directory outside the worker workspace. To stop or redirect an active turn, create its cancellation file. The helper sends ACP session/cancel without waiting for the current turn to finish first. Wait for the actual stop reason and process exit, inspect partial changes and tests, then use --resume with the same session ID, workspace, scope and a new cancellation/report path to send revised instructions. Never overlap two turns on one session. If cancellation fails or times out, verify process exit and the workspace before proceeding.

Read the JSON report after each turn. It includes the selected model, ACP session ID, timings, stop reason, reply, observed tool statuses and permission decisions. For workspace tasks, worker_summary contains the model's structured findings or change/test/blocker arrays when the reply is valid. If worker_summary_error is present, read the original reply and request a corrected summary when needed. Treat model-authored findings and summaries as claims. Verify file changes, test outcomes and relevant line numbers independently. A cancelled, failed or empty turn is not a completed assignment.

Check actual diffs including new files against the baseline, preserve user changes, integrate and independently run relevant tests. Report results, material worker failures and remaining limitations concisely in the user's language.
