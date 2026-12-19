"""Local MCP coordinator for Antigravity ACP workers."""

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from typing import Any

from mcp.server.fastmcp import FastMCP

from ask import MODELS, usage


ASK = Path(__file__).with_name("ask.py")
STATE = Path(os.environ.get("GEMINI_ACP_STATE_DIR", Path.home() / ".codex/gemini-acp/runs"))
TERMINAL = {"completed", "failed", "cancelled", "accepted", "released", "needs_review"}
NOTICES = {"completed", "failed", "cancelled", "blocked", "permission", "steering", "needs_review",
           "needs_attention", "quota", "quota_exhausted"}


def identifier():
    return uuid.uuid4().hex


def owned_paths(paths):
    result = []
    for name in paths:
        path = Path(name)
        if path.is_absolute() or path.drive or path.root or ".." in path.parts or not path.parts:
            raise ValueError(f"Use a relative owned path: {name}")
        normalized = "/".join(path.parts).casefold()
        if normalized not in result:
            result.append(normalized)
    return result


def overlap(left, right):
    return any(a == b or a.startswith(b + "/") or b.startswith(a + "/") for a in left for b in right)


def project_key(workspace, project_root):
    root = Path(project_root or workspace).resolve(strict=True)
    for parent in (root, *root.parents):
        marker = parent / ".git"
        if marker.is_dir():
            root = marker.resolve(strict=True)
            break
        if marker.is_file():
            line = marker.read_text(encoding="utf-8").strip()
            if not line.startswith("gitdir: "):
                break
            gitdir = (parent / line.removeprefix("gitdir: ")).resolve(strict=True)
            common = gitdir / "commondir"
            root = (gitdir / common.read_text(encoding="utf-8").strip()).resolve(strict=True) if common.is_file() else gitdir
            break
    return os.path.normcase(str(root))


@dataclass
class Turn:
    task: str
    commands: list[str]
    timeout: int
    id: str = field(default_factory=identifier)


@dataclass
class Agent:
    model: str
    workspace: str | None
    review: bool
    project: str | None
    files: list[str]
    dependencies: list[str]
    id: str = field(default_factory=identifier)
    status: str = "waiting"
    holds_files: bool = False
    waiting_reason: str | None = None
    queue: deque = field(default_factory=deque)
    process: asyncio.subprocess.Process | None = None
    runner: asyncio.Task | None = None
    current: Turn | None = None
    session_id: str | None = None
    report: Path | None = None
    cancel_file: Path | None = None
    steering: bool = False
    interrupting: bool = False
    steering_messages: dict = field(default_factory=dict)
    turns: int = 0
    completed: int = 0
    failed: int = 0
    cancelled: int = 0
    elapsed_seconds: float = 0.0
    tool_calls: int = 0
    denied_permissions: int = 0

    @property
    def writing(self):
        return bool(self.workspace and not self.review)


class Manager:
    def __init__(self, state=STATE):
        self.run_id = identifier()
        self.directory = state / self.run_id
        self.agents = {}
        self.events = []
        self.changed = asyncio.Event()
        self.closing = False

    def publish(self, kind, agent=None, **data):
        event = {"seq": len(self.events) + 1, "kind": kind, "run_id": self.run_id,
                 "time": datetime.now(timezone.utc).isoformat(), **data}
        if agent:
            event.update(agent_id=agent.id, model=agent.model, status=agent.status)
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "events.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(event, ensure_ascii=False) + "\n")
        self.events.append(event)
        self.changed.set()
        self.changed = asyncio.Event()
        return event

    def view(self, agent):
        return {"run_id": self.run_id, "agent_id": agent.id, "model": agent.model,
                "model_id": MODELS[agent.model] + "-medium", "status": agent.status,
                "workspace": agent.workspace, "review": agent.review, "owned_files": agent.files,
                "project": agent.project, "dependencies": agent.dependencies,
                "holds_files": agent.holds_files, "waiting_reason": agent.waiting_reason,
                "session_id": agent.session_id, "report": str(agent.report) if agent.report else None,
                "steering_supported": agent.steering, "queued_turns": len(agent.queue),
                "current_turn": agent.current.id if agent.current else None,
                "turns": agent.turns, "completed": agent.completed, "failed": agent.failed,
                "cancelled": agent.cancelled, "elapsed_seconds": round(agent.elapsed_seconds, 2),
                "tool_calls": agent.tool_calls, "denied_permissions": agent.denied_permissions}

    def get(self, agent_id):
        if agent_id not in self.agents:
            raise ValueError(f"Unknown agent: {agent_id}")
        return self.agents[agent_id]

    def validate_dependencies(self, agent_id, dependencies):
        def visit(other):
            if other == agent_id:
                raise ValueError("Task dependency cycle")
            for upstream in self.get(other).dependencies:
                visit(upstream)
        for dependency in dependencies:
            visit(dependency)

    def make_turn(self, task, commands, timeout):
        if not task.strip() or timeout < 1:
            raise ValueError("Provide a task and positive timeout")
        return Turn(task, list(commands), timeout)

    def enqueue(self, agent, turn, front=False):
        if turn.commands and not agent.writing:
            raise ValueError("Command approvals require a writing workspace")
        (agent.queue.appendleft if front else agent.queue.append)(turn)
        self.publish("queued", agent, turn_id=turn.id, message=turn.task)

    def start(self, model, task, workspace=None, review=False, files=(), project_root=None,
              dependencies=(), commands=(), timeout=1200, previous_report=None):
        if model not in MODELS:
            raise ValueError("Unknown model")
        if workspace:
            workspace = str(Path(workspace).resolve(strict=True))
            if not Path(workspace).is_dir():
                raise ValueError("Workspace must be a directory")
        if review and not workspace:
            raise ValueError("Review requires a scoped disposable workspace")
        files = owned_paths(files)
        writing = bool(workspace and not review)
        if writing and not files:
            raise ValueError("Declare the owned relative files or directories for a writing agent")
        if files and not writing:
            raise ValueError("Only writing agents own files")
        key = project_key(workspace, project_root) if writing else None
        agent = Agent(model, workspace, review, key, files, list(dependencies))
        self.validate_dependencies(agent.id, dependencies)
        if previous_report:
            agent.report = Path(previous_report)
            data = self.read_report(agent.report)
            if not data or data.get("model") != MODELS[model] + "-medium":
                raise ValueError("Recovery report does not match requested model")
            agent.session_id = data["session_id"]
        turn = self.make_turn(task, commands, timeout)
        if turn.commands and not writing:
            raise ValueError("Command approvals require a writing workspace")
        self.agents[agent.id] = agent
        self.enqueue(agent, turn)
        self.publish("created", agent, worker=self.view(agent))
        self.pump()
        return self.view(agent)

    def pump(self):
        if self.closing:
            return
        for agent in self.agents.values():
            if agent.status != "waiting" or agent.runner or not agent.queue:
                continue
            pending = [dep for dep in agent.dependencies if self.get(dep).status != "accepted"]
            conflicts = [other.id for other in self.agents.values()
                         if other.id != agent.id and other.holds_files and other.project == agent.project
                         and overlap(other.files, agent.files)]
            reason = f"Waiting for accepted dependencies: {pending}" if pending else (
                f"File ownership conflict: {conflicts}" if conflicts else None)
            if reason:
                if agent.waiting_reason != reason:
                    agent.waiting_reason = reason
                    self.publish("blocked", agent, reason=reason)
                continue
            agent.waiting_reason = None
            agent.holds_files = agent.writing
            agent.status = "running"
            agent.current = agent.queue.popleft()
            agent.steering = False
            worker_dir = self.directory / agent.id
            worker_dir.mkdir(parents=True, exist_ok=True)
            previous_report = agent.report
            agent.report = worker_dir / f"{agent.current.id}.json"
            agent.cancel_file = worker_dir / f"{agent.current.id}.cancel"
            agent.runner = asyncio.create_task(self.run_turn(agent, previous_report))
            self.publish("started", agent, turn_id=agent.current.id, report=str(agent.report),
                         owned_files=agent.files, project=agent.project, dependencies=agent.dependencies)

    @staticmethod
    def read_report(path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    async def run_turn(self, agent, previous_report):
        turn = agent.current
        report = agent.report
        loop = asyncio.get_running_loop()
        started = loop.time()
        argv = [sys.executable, str(ASK), agent.model, "--managed", "--timeout", str(turn.timeout),
                "--report", str(report), "--cancel-file", str(agent.cancel_file)]
        if previous_report:
            previous = self.read_report(previous_report) or {}
            if previous.get("session_id"):
                argv += ["--recover", str(previous_report)]
            else:
                self.publish("fresh_session", agent, reason="Previous turn had no recoverable session ID")
        if agent.workspace:
            argv += ["--workspace", agent.workspace]
        if agent.review:
            argv += ["--review"]
        for command in turn.commands:
            argv += ["--allow-command", command]
        task = turn.task
        if agent.writing:
            task = "Owned paths, edit only these: " + ", ".join(agent.files) + "\n" + task
        error_text = ""
        exit_code = None
        try:
            agent.process = await asyncio.create_subprocess_exec(
                *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE)
            agent.process.stdin.write((json.dumps({"task": task}) + "\n").encode())
            await agent.process.stdin.drain()

            async def drain_errors():
                nonlocal error_text
                while True:
                    chunk = await agent.process.stderr.read(4096)
                    if not chunk:
                        return
                    error_text = (error_text + chunk.decode("utf-8", errors="replace"))[-4000:]

            errors = asyncio.create_task(drain_errors())
            try:
                async for line in agent.process.stdout:
                    message = json.loads(line)
                    kind = message.pop("event")
                    if kind == "session":
                        agent.session_id = message["session_id"]
                        agent.steering = message["steering_supported"]
                        message["model_id"] = message.pop("model")
                    elif kind == "steering":
                        request = agent.steering_messages.pop(message["id"], None)
                        if request and message["outcome"] in {"unsupported", "promptRequired"}:
                            self.enqueue(agent, request)
                            message["fallback"] = "queued"
                    self.publish(kind, agent, turn_id=turn.id, **message)
            finally:
                exit_code = await agent.process.wait()
                await errors
        except Exception as error:
            error_text = f"{error_text}\n{error}"
            if agent.process and agent.process.returncode is None:
                agent.cancel_file.touch()
                try:
                    await asyncio.wait_for(agent.process.wait(), 10)
                except TimeoutError:
                    agent.process.kill()
                    await agent.process.wait()
        finally:
            data = self.read_report(report) or {}
            agent.session_id = data.get("session_id") or agent.session_id
            stop = data.get("stop_reason")
            agent.turns += 1
            agent.elapsed_seconds += loop.time() - started
            agent.tool_calls += len(data.get("tools", {}))
            agent.denied_permissions += sum(p.get("outcome") == "cancelled" for p in data.get("permissions", []))
            agent.current = None
            agent.process = None
            agent.runner = None
            agent.steering = False
            for request_id in list(agent.steering_messages):
                self.publish("steering", agent, id=request_id, outcome="unconfirmed")
            agent.steering_messages.clear()
            if exit_code == 0 and stop == "end_turn" and data.get("reply", "").strip():
                agent.status = "completed"
                agent.completed += 1
            elif stop == "cancelled" or (data.get("cancel_forced") and data.get("cancel_cause") == "requested"):
                agent.status = "cancelled"
                agent.cancelled += 1
            else:
                agent.status = "failed"
                agent.failed += 1
            self.publish(agent.status, agent, turn_id=turn.id, report=str(report),
                         stop_reason=stop, exit_code=exit_code, reply=data.get("reply", ""),
                         worker_summary=data.get("worker_summary"),
                         forced=bool(data.get("cancel_forced")),
                         error=(data.get("error") or error_text or None) if agent.status == "failed" or data.get("cancel_forced") else None)
            if (data.get("worker_summary") or {}).get("blockers"):
                self.publish("needs_attention", agent, blockers=data["worker_summary"]["blockers"])
            if agent.queue and (agent.status == "completed" or
                                (agent.interrupting and agent.status == "cancelled" and not agent.writing)):
                agent.status = "waiting"
            elif agent.queue and agent.status != "completed":
                agent.status = "needs_review"
                self.publish("needs_review", agent, reason="Inspect the interrupted or failed turn before continuing queued work.")
            agent.interrupting = False
            self.pump()

    async def send(self, agent_id, message, mode="queue", commands=(), timeout=1200, reviewed_partial=False):
        if mode not in {"queue", "steer", "interrupt"}:
            raise ValueError("Unknown message mode")
        agent = self.get(agent_id)
        turn = self.make_turn(message, commands, timeout)
        if turn.commands and not agent.writing:
            raise ValueError("Command approvals require a writing workspace")
        if agent.status == "running":
            if mode == "steer" and agent.steering and not turn.commands and agent.process:
                agent.steering_messages[turn.id] = turn
                control = {"id": turn.id, "message": (
                    "Stay within your originally assigned scope and approved commands. " + message)}
                agent.process.stdin.write((json.dumps(control) + "\n").encode())
                try:
                    await agent.process.stdin.drain()
                except (BrokenPipeError, ConnectionError):
                    agent.steering_messages.pop(turn.id, None)
                    self.publish("steering", agent, id=turn.id, outcome="unconfirmed")
                    return {"delivery": "unconfirmed", "message_id": turn.id}
                self.publish("steering_sent", agent, message_id=turn.id, message=message)
                return {"delivery": "awaiting_ack", "message_id": turn.id}
            self.enqueue(agent, turn, front=mode == "interrupt")
            if mode == "interrupt":
                agent.interrupting = True
                agent.cancel_file.touch()
                return {"delivery": "interrupt_requested", "message_id": turn.id}
            return {"delivery": "queued", "message_id": turn.id,
                    "reason": "Live steering unavailable or requires new command approvals" if mode == "steer" else None}
        if agent.status in {"failed", "cancelled", "needs_review"} and agent.writing and not reviewed_partial:
            raise ValueError("Inspect partial workspace changes first, then set reviewed_partial=true")
        self.enqueue(agent, turn)
        agent.status = "waiting"
        self.pump()
        return {"delivery": "queued", "message_id": turn.id, "agent": self.view(agent)}

    def continue_(self, agent_id, reviewed_partial):
        agent = self.get(agent_id)
        if agent.status != "needs_review" or not reviewed_partial:
            raise ValueError("Confirm reviewed_partial=true for an agent waiting for review")
        agent.status = "waiting"
        self.pump()
        return self.view(agent)

    def cancel(self, agent_id):
        agent = self.get(agent_id)
        agent.queue.clear()
        agent.interrupting = False
        if agent.status == "running":
            agent.cancel_file.touch()
            self.publish("cancel_requested", agent)
        elif agent.status == "waiting":
            agent.status = "cancelled"
            self.publish("cancelled", agent, reason="Cancelled before dispatch")
            self.pump()
        return self.view(agent)

    def release(self, agent_id, accepted, reviewed_partial=False):
        agent = self.get(agent_id)
        if agent.status not in TERMINAL or agent.runner or agent.queue:
            raise ValueError("Finish or cancel pending work before releasing ownership")
        if accepted and agent.status != "completed":
            raise ValueError("Only a completed result can be accepted")
        if agent.writing and not accepted and not reviewed_partial:
            raise ValueError("Inspect partial workspace changes before releasing ownership")
        agent.status = "accepted" if accepted else "released"
        agent.holds_files = False
        self.publish(agent.status, agent)
        self.pump()
        return self.view(agent)

    def assign(self, agent_id, task, files, dependencies, commands, timeout):
        agent = self.get(agent_id)
        if agent.status not in {"accepted", "released"}:
            raise ValueError("Accept or release the previous assignment before changing ownership")
        self.validate_dependencies(agent_id, dependencies)
        paths = owned_paths(files)
        if agent.writing != bool(paths):
            raise ValueError("Writing assignments require owned paths, other assignments do not")
        turn = self.make_turn(task, commands, timeout)
        if turn.commands and not agent.writing:
            raise ValueError("Command approvals require a writing workspace")
        agent.files, agent.dependencies = paths, list(dependencies)
        self.enqueue(agent, turn)
        agent.status = "waiting"
        self.pump()
        return self.view(agent)

    async def wait(self, after, agent_ids, kinds, timeout):
        if after < 0 or not 0 < timeout <= 300:
            raise ValueError("Invalid cursor or timeout (1-300 seconds)")
        for agent_id in agent_ids:
            self.get(agent_id)
        filters = set(kinds) or NOTICES
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            matches = [e for e in self.events if e["seq"] > after and e["kind"] in filters
                       and (not agent_ids or e.get("agent_id") in agent_ids)][:50]
            if matches:
                return {"events": matches, "cursor": matches[-1]["seq"], "timed_out": False}
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            changed = self.changed
            try:
                await asyncio.wait_for(changed.wait(), remaining)
            except TimeoutError:
                break
        return {"events": [], "cursor": after, "timed_out": True}

    async def shutdown(self):
        self.closing = True
        runners = []
        for agent in self.agents.values():
            if agent.runner:
                agent.queue.clear()
                agent.cancel_file.touch()
                runners.append(agent.runner)
        if runners:
            _, pending = await asyncio.wait(runners, timeout=15)
            for agent in self.agents.values():
                if agent.runner in pending and agent.process and agent.process.returncode is None:
                    agent.process.terminate()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)


manager = Manager()


@asynccontextmanager
async def lifespan(_server):
    try:
        yield {}
    finally:
        await manager.shutdown()


mcp = FastMCP("Antigravity Agents", lifespan=lifespan)


@mcp.tool()
async def start_agent(model: str, task: str, workspace: str | None = None, review: bool = False,
                      owned_files: list[str] | None = None, project_root: str | None = None,
                      depends_on: list[str] | None = None, allow_commands: list[str] | None = None,
                      timeout: int = 1200) -> dict[str, Any]:
    """Start a Medium ACP worker asynchronously. For writes declare owned relative paths and use a scoped workspace. Dependencies wait for accepted results."""
    return manager.start(model, task, workspace, review, owned_files or [], project_root,
                         depends_on or [], allow_commands or [], timeout)


@mcp.tool()
async def send_message(agent_id: str, message: str, mode: str = "queue", allow_commands: list[str] | None = None,
                       timeout: int = 1200, reviewed_partial: bool = False) -> dict[str, Any]:
    """Send an instruction to the same agent. Modes queue, steer (only when advertised), interrupt (cancel and redirect)."""
    return await manager.send(agent_id, message, mode, allow_commands or [], timeout, reviewed_partial)


@mcp.tool()
async def wait_any(after: int = 0, agent_ids: list[str] | None = None, kinds: list[str] | None = None,
                   timeout: int = 45) -> dict[str, Any]:
    """Wait for a matching event or timeout without polling workers. Reuse the returned cursor for the same filter."""
    return await manager.wait(after, agent_ids or [], kinds or [], timeout)


@mcp.tool()
async def list_agents() -> dict[str, Any]:
    """List workers in this MCP instance, their status, session, queue, file ownership and statistics."""
    return {"run_id": manager.run_id, "agents": [manager.view(a) for a in manager.agents.values()]}


@mcp.tool()
async def get_agent(agent_id: str) -> dict[str, Any]:
    """Get a worker's status and latest structured report, including a live checkpoint if available."""
    agent = manager.get(agent_id)
    return {"agent": manager.view(agent), "report": manager.read_report(agent.report) if agent.report else None}


@mcp.tool()
async def cancel_agent(agent_id: str) -> dict[str, Any]:
    """Cancel the active turn and discard queued messages. Inspect partial workspace edits before reassigning."""
    return manager.cancel(agent_id)


@mcp.tool()
async def continue_agent(agent_id: str, reviewed_partial: bool) -> dict[str, Any]:
    """Continue queued work after verifying partial changes from an interrupted or failed turn."""
    return manager.continue_(agent_id, reviewed_partial)


@mcp.tool()
async def accept_result(agent_id: str, accepted: bool = True, reviewed_partial: bool = False) -> dict[str, Any]:
    """Release ownership after verifying results. Accepted results unblock dependent assignments."""
    return manager.release(agent_id, accepted, reviewed_partial)


@mcp.tool()
async def assign_task(agent_id: str, task: str, owned_files: list[str] | None = None,
                      depends_on: list[str] | None = None, allow_commands: list[str] | None = None,
                      timeout: int = 1200) -> dict[str, Any]:
    """Assign a new scope to a released or accepted worker, preserving its ACP session."""
    return manager.assign(agent_id, task, owned_files or [], depends_on or [], allow_commands or [], timeout)


@mcp.tool()
async def agent_history(agent_id: str, run_id: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Read an agent's local event history. Supply an explicit run ID for a previous MCP instance."""
    if not 1 <= limit <= 200:
        raise ValueError("limit must be 1-200")
    if run_id and run_id != manager.run_id:
        if uuid.UUID(hex=run_id).hex != run_id:
            raise ValueError("Invalid run ID")
        with (STATE / run_id / "events.jsonl").open(encoding="utf-8") as source:
            events = [json.loads(line) for line in source]
    else:
        manager.get(agent_id)
        events = manager.events
    return {"run_id": run_id or manager.run_id, "events": [e for e in events if e.get("agent_id") == agent_id][-limit:]}


@mcp.tool()
async def agent_stats() -> dict[str, Any]:
    """Summarize measured worker turn counts, elapsed times, successes, cancellations and failures."""
    workers = [manager.view(agent) for agent in manager.agents.values()]
    return {"run_id": manager.run_id, "agents": workers,
            "totals": {key: round(sum(worker[key] for worker in workers), 2)
                       for key in ("turns", "completed", "failed", "cancelled", "elapsed_seconds", "tool_calls", "denied_permissions")}}


@mcp.tool()
async def quota() -> dict[str, Any]:
    """Read the real shared Gemini and Claude weekly/five-hour quota buckets."""
    try:
        snapshot = await asyncio.to_thread(usage)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        snapshot = {"error": str(error)}
    manager.publish("quota", snapshot=snapshot)
    for group in snapshot.get("groups", []):
        for bucket in group["buckets"]:
            if bucket["remaining_percent"] <= 0:
                manager.publish("quota_exhausted", group=group["name"], bucket=bucket)
    return snapshot


@mcp.tool()
async def recover_agent(previous_report: str, instruction: str, owned_files: list[str] | None = None,
                        project_root: str | None = None, allow_commands: list[str] | None = None,
                        reviewed_partial: bool = False, timeout: int = 1200) -> dict[str, Any]:
    """Recover an ACP session after a server restart from its checkpoint. Verify old process exit and partial edits first."""
    data = manager.read_report(Path(previous_report))
    if not data or not data.get("session_id"):
        raise ValueError("No recoverable ACP session in report")
    model = next((name for name, prefix in MODELS.items() if data.get("model") == prefix + "-medium"), None)
    if not model:
        raise ValueError("Unknown model in report")
    if any(a.session_id == data["session_id"] for a in manager.agents.values()):
        raise ValueError("Session already managed here; use send_message")
    workspace = data["workspace"] if data["workspace_mode"] else None
    if workspace and not data["review"] and not reviewed_partial:
        raise ValueError("Verify partial edits and set reviewed_partial=true")
    return manager.start(model, instruction, workspace, data["review"], owned_files or [], project_root,
                         [], allow_commands or [], timeout, previous_report=previous_report)


if __name__ == "__main__":
    mcp.run(transport="stdio")
