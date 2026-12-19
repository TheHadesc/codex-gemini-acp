# Antigravity subagents for Codex

Use Gemini 4 Neon, Gemini Helium, Claude Sonnet 5.5 and Claude Opus 5.5 as external coding subagents through the Antigravity CLI and Agent Client Protocol (ACP). Codex coordinates workers, integrates changes, and verifies the result. One request such as “Bu özellikte 2 tane Gemini 4 Neon'la çalış” covers delegation and follow-ups for the task.

## Requirements

- Windows with PowerShell and Python 3.8 or newer.
- Antigravity CLI installed at the default Windows path, `%LOCALAPPDATA%\agy\bin\agy.exe`, with a signed-in account that has access to the requested model.
- For the MCP server, Python 3.11 or newer and [uv](https://docs.astral.sh/uv/) for the MCP SDK dependency.

## Install the skill

Run from the root of this checkout. If you already have a copy of the skill, review or merge your local changes before replacing it.

```powershell
$skills = Join-Path $HOME '.codex\skills'
New-Item -ItemType Directory -Force $skills | Out-Null
Copy-Item -LiteralPath .\gemini-acp -Destination $skills -Recurse
```

## Register the local MCP server

From this checkout, install the locked dependencies and register the server.

```powershell
uv sync --locked
$server = Join-Path $HOME '.codex\skills\gemini-acp\scripts\server.py'
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
codex mcp add antigravity-agents -- $python $server
```

Keep the checkout because it contains the MCP runtime. The server is optional so a server failure does not block Codex startup. The skill also supports the direct CLI if MCP tools are unavailable.

### MCP tools

| Tool | Purpose |
| --- | --- |
| start_agent | Launch a Medium worker with a task, optional workspace and dependencies |
| send_message | Queue a follow-up, request native steering, or interrupt and redirect |
| wait_any | Await events with a cursor, including completion and failure |
| list_agents / get_agent | Read current worker status and checkpointed reports |
| cancel_agent / continue_agent | Cancel work or resume queued work after partial edits are reviewed |
| accept_result | Verify completion and release file ownership or unlock dependencies |
| assign_task | Reuse a worker for a new scope |
| agent_history / agent_stats | Read local event history and measured worker statistics |
| quota / recover_agent | Check shared account quota or recover a worker from a previous report |

The manager keeps workers and buffered events for its MCP process. Reports and event history are stored locally under `~/.codex/gemini-acp/runs/<run-id>`. Completion is delivered through an event-driven wait call within an active Codex turn. A stopped chat cannot be independently awakened by this server.

Live steering is capability-gated. Antigravity ACP 1.6.1 does not implement the steering extension, so instructions sent in steer mode are queued on that version. Interrupt mode uses ACP cancellation and the same session for the revised instruction. Writing tasks pause for review of partial changes before continuing.

Add the following to your user-level `~/.codex/AGENTS.md` so plain-language requests select the right agent in new chats.

> When I ask to work with a Neon, Helium, Claude Sonnet 5.5 or Claude Opus 5.5 agent, use $gemini-acp at ~/.codex/skills/gemini-acp/SKILL.md. Run the requested model through the antigravity-agents MCP or its ACP CLI fallback at Medium effort. Keep coordinating the requested workers until the task is complete. Handle follow-ups and verification without asking me to name the workers again. If ACP is unavailable, report the failure without substituting a native Codex agent.

## Try it

In a Codex chat, ask “Bir Neon ajanıyla bu diff'i incele.” You can also run the client directly from this checkout.

```powershell
$ask = '.\gemini-acp\scripts\ask.py'
python $ask neon 'Remember the word TOPAZ and reply READY.'
python $ask neon --resume '<session-id from stderr>' 'What word did I ask you to remember?'
python $ask helium --effort medium 'Review this algorithm for edge cases.'
python $ask sonnet 'Review this algorithm for edge cases.'
python $ask opus 'Review this algorithm for edge cases.'
```

The available model choices are neon, helium, sonnet and opus. All use Medium reasoning effort. If no model is requested, Codex uses Neon Medium.

## Review and manage workers

Use a scoped disposable copy for a read-only review. Include relevant current changes and omit credentials and unrelated data. The client selects ACP plan mode and denies permission requests.

```powershell
python $ask sonnet --review --workspace '<snapshot>' --report '<new-report.json>' 'Review the files for regressions.'
```

For active workers, pass a distinct, initially absent cancellation file and report file.

```powershell
python $ask neon --cancel-file '<new-cancel-file>' --report '<new-report.json>' 'Investigate the task.'
```

From another terminal, create the cancellation file to request ACP cancellation. After the process exits, inspect its report and partial changes. Use `--resume` with the original session ID and new control/report paths to redirect the worker. This stops the active turn before starting the next one.

The JSON report contains the actual model and session ID, stop reason, timing, reply, tool statuses and permission decisions. For workspace tasks, it also collects the worker's findings or file changes, tests and blockers in `worker_summary` when its reply is valid. The original reply remains available if parsing fails. Keep reports local because they may contain task details.

## Quota and recovery

```powershell
python $ask --usage
python $ask neon --recover '<previous-report.json>' --report '<new-report.json>' 'Continue the unfinished work after checking the current files.'
```

The quota command returns the remaining weekly and five-hour percentages and reset times for the shared Gemini and Claude groups. Codex checks them before and after a batch of worker assignments. The figures are account-wide and cannot identify individual worker usage.

The result report is checkpointed while the turn is running, including the session and process IDs. Timeouts request cancellation before terminating the ACP process. Recovery checks that an interrupted process is no longer running and restores the session and review/workspace mode from the report. Supply a new instruction and new report path. Check partial edits before continuing. Command approvals must be supplied again.

For parallel edits, Codex creates and attaches separate Git worktrees, verifies the diffs and integrates them into the original checkout. See the skill for handling uncommitted changes and cleanup.

The client uses a temporary directory for advice. For direct edits, pass `--workspace` and scope the task to the relevant files. Pass `--allow-command` once per reviewed command. Workspace scope and instructions do not provide OS-level isolation. Prompts and any project context read by the worker are processed by Antigravity.

See [the skill](gemini-acp/SKILL.md) for delegation, parallel work, and follow-up details.

Run `python tests/smoke.py` from the checkout to test quota, review, cancellation, report-based recovery and JSON reports against real ACP sessions. It uses the signed-in Antigravity account.

Run `uv run --locked python tests/mcp_smoke.py` to exercise the MCP tool catalog, events, message queue, interruption, dependencies, ownership, statistics and session recovery across server restarts.
