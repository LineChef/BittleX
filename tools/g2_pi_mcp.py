#!/usr/bin/env python3
"""Read-only MCP server for G2's Pi: typed tools over tools/pi_read.sh (stdio, standard library only).

Every tool maps to one FIXED pi_read.sh subcommand; arguments go to the script as separate argv items (never through a shell) and the
script validates them again. Nothing here can write to the Pi, move G2, deploy or restart a service. Needs G2_PI in the environment.
Register it with an MCP client as a stdio server running  python3 <repo>/tools/g2_pi_mcp.py  (G2_PI comes from the environment).
"""
import json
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
    "pi_journal": ("Voice-service log lines matching a pattern since a time (last 40). PATTERN/SINCE: letters, digits, space | : _ . - only.",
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
}
REQUIRED = {"pi_pics_pull": ["stamp"]}


def tool_list():
    return [{"name": n, "description": d,
             "inputSchema": {"type": "object", "properties": p, "required": REQUIRED.get(n, []), "additionalProperties": False},
             "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
            for n, (d, p, _) in TOOLS.items()]


def call_tool(name, args):
    if name not in TOOLS:
        return f"unknown tool: {name}", True
    for key in REQUIRED.get(name, []):
        if key not in args:
            return f"missing argument: {key}", True
    argv = ["bash", str(SCRIPT)] + TOOLS[name][2](args)
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return f"could not verify: no answer from the Pi within {TIMEOUT_S} s", True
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
        try:
            reply = handle(json.loads(line))
        except Exception as e:  # never die on one bad message
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": str(e)}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
