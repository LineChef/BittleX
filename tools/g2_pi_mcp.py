#!/usr/bin/env python3
"""Read-only MCP server for G2's Pi: typed tools over tools/pi_read.sh (stdio, standard library only).

Every tool maps to one FIXED pi_read.sh subcommand; arguments go to the script as separate argv items (never through a shell) and the
script validates them again. Nothing here can write to the Pi, move G2, deploy or restart a service. Needs G2_PI in the environment.
Register it with an MCP client as a stdio server running  python3 <repo>/tools/g2_pi_mcp.py  (G2_PI comes from the environment).
"""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("pi_read.sh")
TIMEOUT_S = 40
STR = {"type": "string"}


def _int(desc):
    return {"type": "integer", "minimum": 1, "description": desc}


# name -> (description, input properties, builder(args) -> argv after the subcommand)
TOOLS = {
    "pi_status": ("What is running on the Pi (voice, exploration, a goal), the deployed commit, the clock and NTP state.",
                  {}, lambda a: ["status"]),
    "pi_battery": ("The last logged pack readings and the percent for the newest. The log is only as fresh as its time.",
                   {}, lambda a: ["battery"]),
    "pi_journal": ("Voice-service log lines matching a pattern since a time (last 40). PATTERN/SINCE: letters, digits, space | : _ . - only; SINCE 'boot' = this boot only.",
                   {"pattern": STR, "since": STR, "width": _int("cut each line at this many characters, up to 3000")},
                   lambda a: ["journal", a.get("pattern", "g2.goal"), a.get("since", "10 minutes ago"), str(a.get("width", 200))]),
    "pi_falls": ("The three newest fall records (names), or the contents of one fall record by NAME (digits and _).",
                 {"name": STR}, lambda a: ["falls"] + ([a["name"]] if a.get("name") else [])),
    "pi_goal_log": ("The last N lines of the goal session log.", {"n": _int("lines, default 20")},
                    lambda a: ["goal-log", str(a.get("n", 20))]),
    "pi_goal_running": ("RUNNING or IDLE: whether a goal session is running.", {}, lambda a: ["goal-running"]),
    "pi_data": ("The last N lines of one data log: stand_episodes, sag_events, liedown_events, leg_check, motion_events, command_log; "
                "or name 'list' for what exists.",
                {"name": {"type": "string", "enum": ["list", "stand_episodes", "sag_events", "liedown_events", "leg_check",
                                                       "motion_events", "command_log"]},
                 "n": _int("lines, default 40")},
                lambda a: ["data", a.get("name", "list"), str(a.get("n", 40))]),
    "pi_pics": ("The basket run's newest picture folders, or the file names in one folder by STAMP (digits and _).",
                {"stamp": STR}, lambda a: ["pics"] + ([a["stamp"]] if a.get("stamp") else [])),
    "pi_pics_pull": ("Copy one basket-run picture folder from the Pi to this Mac's temp dir and return the path (reads the Pi only).",
                     {"stamp": STR}, lambda a: ["pics-pull", a["stamp"]]),
    "pi_goal_journal": ("The last N goal journal records (JSON lines: session ends, attempts, settings, room light).",
                        {"n": _int("records, default 5, up to 200")}, lambda a: ["goal-journal", str(a.get("n", 5))]),
    "pi_diag_list": ("The newest 10 diag sessions (id, events, warnings, length).", {}, lambda a: ["diag-list"]),
    "pi_diag": ("The diag report (walks, speech lag, wake word, API, camera, problems) for the newest session, one session id "
                "(like 20261213T024501_1a74), or the newest session of a kind (explore, voice, ...).",
                {"session": STR, "kind": STR},
                lambda a: ["diag"] + ([a["session"]] if a.get("session") else [a["kind"]] if a.get("kind") else [])),
    "pi_cmds": ("What the Pi sent the BiBoard and what the board did on its own (not_from_pi), over the last HOURS (up to 72).",
                {"hours": {"type": "number", "exclusiveMinimum": 0, "maximum": 72, "description": "default 1"},
                 "board_only": {"type": "boolean", "description": "only the board's own lines"}},
                lambda a: ["cmds", str(a.get("hours", 1))] + (["board"] if a.get("board_only") else [])),
    "pi_health": ("Pi health now: low-power and heat flags (now and since boot, decoded), temperature, memory and swap, disk, "
                  "clock sync, uptime.", {}, lambda a: ["health"]),
    "pi_memlog": ("The memory log summary over the last HOURS (up to 72): lowest available memory, swap, pressure, OOM kills.",
                  {"hours": {"type": "number", "exclusiveMinimum": 0, "maximum": 72, "description": "default 2"}},
                  lambda a: ["memlog", str(a.get("hours", 2))]),
    "pi_runs": ("The newest 20 entries of ~/g2_runs, or of a folder in it (like basket_run or auto/20261213), with times and sizes.",
                {"subpath": STR}, lambda a: ["runs"] + ([a["subpath"]] if a.get("subpath") else [])),
    "pi_run_file": ("The last N lines (up to 400) of one file under ~/g2_runs (SUBPATH like basket_run/x.jsonl).",
                    {"subpath": STR, "n": _int("lines, default 40")}, lambda a: ["run-file", a["subpath"], str(a.get("n", 40))]),
    "pi_logs_pull": ("Copy the goal journal and the memory log from the Pi to this Mac's temp dir and return the path (reads the Pi only).",
                     {}, lambda a: ["logs-pull"]),
}
REQUIRED = {"pi_pics_pull": ["stamp"], "pi_run_file": ["subpath"]}


def tool_list():
    return [{"name": n, "description": d,
             "inputSchema": {"type": "object", "properties": p, "required": REQUIRED.get(n, []), "additionalProperties": False},
             "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
            for n, (d, p, _) in TOOLS.items()]


def _child_env():
    """The environment for pi_read.sh. The client may start this server with a PATH of only a virtualenv's bin (2026-12-18), which has no bash, ssh or scp:
    every call then failed before it ran. The standard system folders are always on the child's PATH."""
    env = dict(os.environ)
    base = ["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    have = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    env["PATH"] = os.pathsep.join(have + [p for p in base if p not in have])
    return env


def call_tool(name, args):
    if name not in TOOLS:
        return f"unknown tool: {name}", True
    for key in REQUIRED.get(name, []):
        if key not in args:
            return f"missing argument: {key}", True
    argv = ["/bin/bash", str(SCRIPT)] + TOOLS[name][2](args)
    # Own process group: when the Pi stops answering mid-call, ssh (a grandchild of bash) keeps the output pipe open, and subprocess.run's
    # timeout only killed bash, then waited on the pipe forever: the server went silent and the client gave up after 30 minutes (2026-12-18).
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True, env=_child_env())
    try:
        so, se = proc.communicate(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        return f"could not verify: no answer from the Pi within {TIMEOUT_S} s", True
    r = subprocess.CompletedProcess(argv, proc.returncode, so, se)
    out = (r.stdout + r.stderr).strip()
    if r.returncode == 2:  # pi_read.sh refused the arguments; nothing was sent to the Pi
        return out or "refused", True
    if r.returncode != 0:
        return f"could not verify (exit {r.returncode}): {out or 'no output'}", True
    return out or "(no output)", False


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:  # notification: no reply
        return None
    if method == "initialize":
        ver = (msg.get("params") or {}).get("protocolVersion", "2025-06-18")
        result = {"protocolVersion": ver, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "g2-pi", "version": "1.0.0"},
                  "instructions": "Read-only views of G2's Pi logs and state. Nothing here moves G2 or changes the Pi."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_list()}
    elif method == "tools/call":
        p = msg.get("params") or {}
        text, err = call_tool(p.get("name", ""), p.get("arguments") or {})
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = None
        try:
            msg = json.loads(line)
            reply = handle(msg)
        except Exception as e:  # never die on one bad message; the error carries the request's id, or the client waits for an answer that never comes
            mid = msg.get("id") if isinstance(msg, dict) else None
            reply = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}} if mid is not None else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
