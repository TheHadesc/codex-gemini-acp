# Antigravity subagents for Codex

Use Gemini 4 Neon, Gemini 4 Hydrogen, Gemini Helium, Claude Sonnet 5.5 and Claude Opus 5.5 as external coding subagents through the Antigravity CLI and Agent Client Protocol (ACP). Codex coordinates workers, integrates changes, and verifies the result. One request such as “Bu özellikte 2 tane Gemini 4 Neon'la çalış” covers delegation and follow-ups for the task.

## Requirements

- Windows with PowerShell and Python 3.8 or newer.
- Antigravity CLI installed at the default Windows path, `%LOCALAPPDATA%\agy\bin\agy.exe`, with a signed-in account that has access to the requested model.

## Install the skill

Run from the root of this checkout. If you already have a copy of the skill, review or merge your local changes before replacing it.

```powershell
$skills = Join-Path $HOME '.codex\skills'
New-Item -ItemType Directory -Force $skills | Out-Null
Copy-Item -LiteralPath .\gemini-acp -Destination $skills -Recurse
```

Add the following to your user-level `~/.codex/AGENTS.md` so plain-language requests select the right agent in new chats.

> When I ask to work with a Neon, Hydrogen, Helium, Claude Sonnet 5.5 or Claude Opus 5.5 agent, use $gemini-acp at ~/.codex/skills/gemini-acp/SKILL.md. Run the requested model through Antigravity ACP at Medium effort. Keep coordinating the requested workers until the task is complete. Handle follow-ups and verification without asking me to name the workers again. If ACP is unavailable, report the failure without substituting a native Codex agent.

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

The available model choices are neon, hydrogen, helium, sonnet and opus. All use Medium reasoning effort. If no model is requested, Codex uses Neon Medium.

The client uses a temporary directory for advice. For direct edits, pass `--workspace` and scope the task to the relevant files. Pass `--allow-command` once per reviewed command. Workspace scope and instructions do not provide OS-level isolation. Prompts and any project context read by the worker are processed by Antigravity.

See [the skill](gemini-acp/SKILL.md) for delegation, parallel work, and follow-up details.
