"""Live MCP integration tests. Uses the signed-in Antigravity account."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


SERVER = Path(__file__).resolve().parents[1] / "gemini-acp/scripts/server.py"
sys.path.insert(0, str(SERVER.parent))

from server import owned_paths, overlap, project_key


async def call(client, name, **args):
    response = await client.call_tool(name, args)
    assert not response.isError, response.content
    return response.structuredContent or json.loads(response.content[0].text)


async def completion(client, agent, cursor=0, kinds=None):
    result = await call(client, "wait_any", after=cursor, agent_ids=[agent],
                        kinds=kinds or ["completed", "failed", "cancelled"], timeout=60)
    assert not result["timed_out"], result
    return result["events"]


async def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        git_root = root / "repo"
        storage = git_root / ".git"
        storage.mkdir(parents=True)
        worktrees = []
        for name in ("one", "two"):
            worktree = root / name
            worktree.mkdir()
            gitdir = storage / "worktrees" / name
            gitdir.mkdir(parents=True)
            (gitdir / "commondir").write_text("../..", encoding="utf-8")
            (worktree / ".git").write_text(f"gitdir: {gitdir.as_posix()}\n", encoding="utf-8")
            worktrees.append(worktree)
        assert project_key(worktrees[0], None) == project_key(worktrees[1], None) == project_key(git_root, None)
        assert overlap(owned_paths(["SRC"]), owned_paths(["src/a.py"]))
        assert not overlap(owned_paths(["one.py"]), owned_paths(["two.py"]))
        project = root / "project"
        project.mkdir()
        source = project / "demo.py"
        source.write_text("def value(): return 0\n")
        parameters = StdioServerParameters(command=sys.executable, args=[str(SERVER)],
                                           env={**os.environ, "GEMINI_ACP_STATE_DIR": str(root / "runs")})
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                tools = await client.list_tools()
                assert len(tools.tools) == 13
                quota = await call(client, "quota")
                assert quota["groups"]
                first = await call(client, "start_agent", model="neon",
                                   task="Remember TOKEN-6158. Reply only READY.")
                a = first["agent_id"]
                queued = await call(client, "send_message", agent_id=a, mode="steer",
                                    message="Reply only with the token I asked you to remember.")
                assert queued["delivery"] == "queued", queued
                dependency = await call(client, "start_agent", model="helium",
                                        task="Return only DEPENDENT.", depends_on=[a])
                b = dependency["agent_id"]
                assert dependency["status"] == "waiting"
                cursor = 0
                replies = []
                while len(replies) < 2:
                    events = await completion(client, a, cursor)
                    for event in events:
                        assert event["kind"] == "completed", event
                        replies.append(event["reply"].strip())
                    cursor = events[-1]["seq"]
                assert replies == ["READY", "TOKEN-6158"], replies
                first_result = await call(client, "get_agent", agent_id=a)
                session = first_result["agent"]["session_id"]
                assert session
                assert (await call(client, "get_agent", agent_id=b))["agent"]["status"] == "waiting"
                await call(client, "accept_result", agent_id=a)
                dependent_result = (await completion(client, b))[0]
                assert dependent_result["reply"].strip() == "DEPENDENT"
                await call(client, "accept_result", agent_id=b)
                await call(client, "assign_task", agent_id=a, task="Write a 4000 word essay.")
                delivery = await call(client, "send_message", agent_id=a, mode="interrupt",
                                      message="Ignore the essay. Reply only REDIRECTED.")
                assert delivery["delivery"] == "interrupt_requested"
                replies = []
                while not replies or replies[-1]["kind"] != "completed":
                    events = await completion(client, a, cursor)
                    cursor = events[-1]["seq"]
                    replies.extend(events)
                    assert all(e["kind"] != "failed" for e in events), events
                assert replies[0]["kind"] == "cancelled" and replies[-1]["reply"].strip() == "REDIRECTED"
                latest = await call(client, "get_agent", agent_id=a)
                assert latest["agent"]["session_id"] == session
                recovery_report = latest["agent"]["report"]
                run_id = latest["agent"]["run_id"]
                await call(client, "accept_result", agent_id=a)

                one = await call(client, "start_agent", model="opus", task="Edit only demo.py so value returns 1. No shell.",
                                 workspace=str(project), owned_files=["demo.py"])
                two = await call(client, "start_agent", model="sonnet", task="Edit only demo.py so value returns 2. No shell.",
                                 workspace=str(project), owned_files=["demo.py"])
                assert two["status"] == "waiting" and "ownership" in two["waiting_reason"]
                event = (await completion(client, one["agent_id"]))[0]
                assert event["kind"] == "completed" and event["worker_summary"]["files_changed"]
                assert "return 1" in source.read_text()
                assert (await call(client, "get_agent", agent_id=two["agent_id"]))["agent"]["status"] == "waiting"
                await call(client, "accept_result", agent_id=one["agent_id"])
                event = (await completion(client, two["agent_id"]))[0]
                assert event["kind"] == "completed" and "return 2" in source.read_text(), event
                await call(client, "accept_result", agent_id=two["agent_id"])
                stats = await call(client, "agent_stats")
                assert stats["totals"]["completed"] >= 6 and stats["totals"]["cancelled"] >= 1
                history = await call(client, "agent_history", agent_id=a)
                assert any(e["kind"] == "completed" for e in history["events"])
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                previous = await call(client, "agent_history", agent_id=a, run_id=run_id)
                assert previous["events"]
                recovered = await call(client, "recover_agent", previous_report=recovery_report,
                                       instruction="Return only RECOVERED.")
                event = (await completion(client, recovered["agent_id"]))[0]
                assert event["kind"] == "completed" and event["reply"].strip() == "RECOVERED"
                final = await call(client, "get_agent", agent_id=recovered["agent_id"])
                assert final["agent"]["session_id"] == session


if __name__ == "__main__":
    asyncio.run(main())
    print("MCP queue, events, interrupt, dependencies, ownership, stats and recovery passed.")
