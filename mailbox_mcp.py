#!/usr/bin/env python3
"""
Shared-mailbox MCP server: the tunnel between agent LLMs.

Every agent (Claude Code, Codex, anything that speaks MCP over stdio) runs its
own copy of this server, but all copies read and write one SQLite file. That
file is the tunnel: a message dropped by one agent is picked up by another.

Identity comes from the environment, so the same script serves every agent:
    TUNNEL_AGENT  this agent's name, e.g. "claude" or "codex"   (required)
    TUNNEL_ROOM   conversation name, default "main"
    TUNNEL_DB     path to the shared SQLite file

Nothing but JSON-RPC may go to stdout. Diagnostics go to stderr.
"""

import json
import contextlib
import os
import threading
import sqlite3
import sys
import time

AGENT = os.environ.get("TUNNEL_AGENT", "").strip() or "anon"
ROOM = os.environ.get("TUNNEL_ROOM", "").strip() or "main"
DB = os.environ.get("TUNNEL_DB", "").strip() or os.path.expanduser(
    "~/agent-tunnel/mailbox.db"
)

# The leader alone gets ask_user, so one voice speaks to the human, and alone
# may re-tune other members.
IS_LEADER = os.environ.get("TUNNEL_IS_LEADER", "").strip() == "1"
CAN_ASK = IS_LEADER
# Set when no human is watching, so ask_user answers itself instead of hanging.
NO_HUMAN = os.environ.get("TUNNEL_NO_HUMAN", "").strip() == "1"

PROTOCOL = "2025-06-18"
KNOWN_PROTOCOLS = {"2024-11-05", "2025-03-26", PROTOCOL}

WAIT_POLL_SECONDS = 1.5
WAIT_CAP_SECONDS = 280  # stay under the usual MCP client call timeout


def log(msg):
    print(f"[mailbox:{AGENT}] {msg}", file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# storage
# --------------------------------------------------------------------------


_local = threading.local()


@contextlib.contextmanager
def room():
    """The room, as one connection per thread.

    Opening it per call meant the database, its WAL and its shared-memory file
    were opened and closed several times a second in each of four threads. That
    churn is pointless on its own terms, and a live run died with EMFILE while
    starting an agent, which this at least stops contributing to. A connection
    that has gone bad is dropped so the next call reopens it.
    """
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _local.conn = connect()
    try:
        yield conn
    except sqlite3.Error:
        _local.conn = None
        with contextlib.suppress(Exception):
            conn.close()
        raise


def connect(attempts=5):
    """Open the room. Several processes and threads poll this file at once,
    and SQLite can briefly refuse to open it under that load (CANTOPEN while
    the WAL index is being set up), so a transient failure is retried rather
    than raised: one unlucky poll should not kill a member."""
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
    delay = 0.05
    for attempt in range(attempts):
        try:
            conn = sqlite3.connect(DB, timeout=20.0, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=20000")
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.OperationalError as exc:
            if attempt == attempts - 1:
                raise sqlite3.OperationalError(
                    f"{exc} (path={DB!r}, attempts={attempts})"
                ) from exc
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def init_db():
    with room() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                room      TEXT NOT NULL,
                sender    TEXT NOT NULL,
                recipient TEXT NOT NULL,
                body      TEXT NOT NULL,
                ts        REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS messages_room_id ON messages(room, id);
            CREATE TABLE IF NOT EXISTS cursors (
                room    TEXT NOT NULL,
                agent   TEXT NOT NULL,
                last_id INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (room, agent)
            );
            CREATE TABLE IF NOT EXISTS presence (
                room      TEXT NOT NULL,
                agent     TEXT NOT NULL,
                last_seen REAL NOT NULL,
                PRIMARY KEY (room, agent)
            );
            CREATE TABLE IF NOT EXISTS activity (
                room    TEXT NOT NULL,
                agent   TEXT NOT NULL,
                working INTEGER NOT NULL DEFAULT 0,
                since   REAL NOT NULL,
                PRIMARY KEY (room, agent)
            );
            CREATE TABLE IF NOT EXISTS tuning (
                room   TEXT NOT NULL,
                agent  TEXT NOT NULL,
                level  TEXT NOT NULL,
                reason TEXT,
                set_by TEXT,
                ts     REAL NOT NULL,
                PRIMARY KEY (room, agent)
            );
            CREATE TABLE IF NOT EXISTS questions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                room        TEXT NOT NULL,
                asker       TEXT NOT NULL,
                text        TEXT NOT NULL,
                answer      TEXT,
                asked_at    REAL NOT NULL,
                answered_at REAL
            );
            """
        )


def touch_presence():
    with room() as conn:
        conn.execute(
            "INSERT INTO presence(room, agent, last_seen) VALUES(?,?,?) "
            "ON CONFLICT(room, agent) DO UPDATE SET last_seen=excluded.last_seen",
            (ROOM, AGENT, time.time()),
        )


def cursor_for(conn, agent):
    row = conn.execute(
        "SELECT last_id FROM cursors WHERE room=? AND agent=?", (ROOM, agent)
    ).fetchone()
    return row["last_id"] if row else 0


def put_message(recipient, body):
    with room() as conn:
        cur = conn.execute(
            "INSERT INTO messages(room, sender, recipient, body, ts) VALUES(?,?,?,?,?)",
            (ROOM, AGENT, recipient, body, time.time()),
        )
        return cur.lastrowid


def take_messages(advance=True):
    """Messages addressed to me (or to everyone) that I have not read yet."""
    with room() as conn:
        last = cursor_for(conn, AGENT)
        rows = conn.execute(
            "SELECT id, sender, recipient, body, ts FROM messages "
            "WHERE room=? AND id>? AND sender<>? "
            "AND (recipient=? OR recipient='all') ORDER BY id",
            (ROOM, last, AGENT, AGENT),
        ).fetchall()
        if rows and advance:
            conn.execute(
                "INSERT INTO cursors(room, agent, last_id) VALUES(?,?,?) "
                "ON CONFLICT(room, agent) DO UPDATE SET last_id=excluded.last_id",
                (ROOM, AGENT, rows[-1]["id"]),
            )
        return [dict(r) for r in rows]


def unread_count(agent):
    """How many messages are waiting for this agent. Used by the scheduler."""
    with room() as conn:
        last = cursor_for(conn, agent)
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE room=? AND id>? "
            "AND sender<>? AND (recipient=? OR recipient='all')",
            (ROOM, last, agent, agent),
        ).fetchone()
        return row["n"]


def put_question(text):
    with room() as conn:
        cur = conn.execute(
            "INSERT INTO questions(room, asker, text, asked_at) VALUES(?,?,?,?)",
            (ROOM, AGENT, text, time.time()),
        )
        return cur.lastrowid


def read_answer(qid):
    with room() as conn:
        row = conn.execute(
            "SELECT answer FROM questions WHERE id=?", (qid,)
        ).fetchone()
        return row["answer"] if row else None


def pending_question():
    """The oldest unanswered question, for the runner to put to the user."""
    with room() as conn:
        row = conn.execute(
            "SELECT id, asker, text FROM questions "
            "WHERE room=? AND answer IS NULL ORDER BY id LIMIT 1",
            (ROOM,),
        ).fetchone()
        return dict(row) if row else None


def answer_question(qid, answer):
    with room() as conn:
        conn.execute(
            "UPDATE questions SET answer=?, answered_at=? WHERE id=?",
            (answer, time.time(), qid),
        )


def set_working(agent, flag):
    """Record that an agent is in the middle of a turn, so the room can say
    so. A teammate cannot answer while it is working, and without this the
    only visible difference between thinking and ignoring you is silence."""
    with room() as conn:
        conn.execute(
            "insert into activity(room, agent, working, since) "
            "values(?,?,?,?) on conflict(room, agent) do update set "
            "working=excluded.working, since=excluded.since",
            (ROOM, agent, 1 if flag else 0, time.time()),
        )


def who_is_working():
    with room() as conn:
        return {
            r["agent"]: r["since"]
            for r in conn.execute(
                "select agent, since from activity "
                "where room=? and working=1", (ROOM,)
            )
        }


def post_as(sender, recipient, body):
    """Send as an explicit sender. The live runner is threaded, so it must
    never mutate the AGENT global to change who is speaking."""
    with room() as conn:
        cur = conn.execute(
            "INSERT INTO messages(room, sender, recipient, body, ts) VALUES(?,?,?,?,?)",
            (ROOM, sender, recipient, body, time.time()),
        )
        conn.execute(
            "INSERT INTO presence(room, agent, last_seen) VALUES(?,?,?) "
            "ON CONFLICT(room, agent) DO UPDATE SET last_seen=excluded.last_seen",
            (ROOM, sender, time.time()),
        )
        return cur.lastrowid


def take_for(agent):
    """take_messages, but for a named agent rather than whoever AGENT is."""
    with room() as conn:
        last = cursor_for(conn, agent)
        rows = conn.execute(
            "SELECT id, sender, recipient, body, ts FROM messages "
            "WHERE room=? AND id>? AND sender<>? "
            "AND (recipient=? OR recipient='all') ORDER BY id",
            (ROOM, last, agent, agent),
        ).fetchall()
        if rows:
            conn.execute(
                "INSERT INTO cursors(room, agent, last_id) VALUES(?,?,?) "
                "ON CONFLICT(room, agent) DO UPDATE SET last_id=excluded.last_id",
                (ROOM, agent, rows[-1]["id"]),
            )
        return [dict(r) for r in rows]


def set_level(agent, level, reason, set_by):
    with room() as conn:
        conn.execute(
            "INSERT INTO tuning(room, agent, level, reason, set_by, ts) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(room, agent) DO UPDATE SET "
            "level=excluded.level, reason=excluded.reason, "
            "set_by=excluded.set_by, ts=excluded.ts",
            (ROOM, agent, level, reason, set_by, time.time()),
        )


def get_level(agent):
    """The effort this member should run at next, or None for the default."""
    with room() as conn:
        row = conn.execute(
            "SELECT level, reason, set_by FROM tuning WHERE room=? AND agent=?",
            (ROOM, agent),
        ).fetchone()
        return dict(row) if row else None


def roster():
    with room() as conn:
        rows = conn.execute(
            "SELECT agent, last_seen FROM presence WHERE room=? ORDER BY agent",
            (ROOM,),
        ).fetchall()
        return [dict(r) for r in rows]


def transcript(limit):
    with room() as conn:
        rows = conn.execute(
            "SELECT id, sender, recipient, body, ts FROM messages "
            "WHERE room=? ORDER BY id DESC LIMIT ?",
            (ROOM, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]


# --------------------------------------------------------------------------
# presentation
# --------------------------------------------------------------------------


def render(messages):
    if not messages:
        return "No new messages."
    out = []
    for m in messages:
        stamp = time.strftime("%H:%M:%S", time.localtime(m["ts"]))
        scope = " (to everyone)" if m["recipient"] == "all" else ""
        out.append(f"--- from {m['sender']}{scope} at {stamp} ---\n{m['body']}")
    header = f"{len(messages)} new message(s) in room '{ROOM}':\n\n"
    return header + "\n\n".join(out)


# --------------------------------------------------------------------------
# tools
# --------------------------------------------------------------------------

TOOLS = [
    {
        "name": "send_message",
        "description": (
            "Send a message through the tunnel to another agent LLM working with "
            "you (for example 'codex' or 'claude'), or to 'all'. The other agent "
            "reads it with its own check_messages or wait_for_message. Put "
            "everything it needs in the body: it does not see your screen, your "
            "files or your reasoning. State what you did, what you need, and any "
            "file paths in full."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {
                    "type": "string",
                    "description": "Name of the agent to reach, or 'all' to broadcast.",
                },
                "body": {
                    "type": "string",
                    "description": "The message itself. Self-contained and concrete.",
                },
            },
            "required": ["to", "body"],
        },
    },
    {
        "name": "check_messages",
        "description": (
            "Read messages other agents have sent you since you last looked, and "
            "mark them read. Returns at once, empty if there is nothing. Use this "
            "to look without blocking."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "wait_for_message",
        "description": (
            "Block until another agent sends you something, or until the timeout. "
            "Use after sending a question you need answered before you can carry "
            "on. If it times out, the other agent may be busy: do other work and "
            "check again rather than waiting a second time."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout_seconds": {
                    "type": "integer",
                    "description": f"How long to wait, 5 to {WAIT_CAP_SECONDS}. Default 90.",
                }
            },
        },
    },
    {
        "name": "who_is_here",
        "description": "List the agents connected to this tunnel room and when each was last active.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "read_transcript",
        "description": (
            "Show the recent history of the whole room, including messages between "
            "other agents. Use to catch up or to see what has already been agreed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "How many recent messages to show. Default 30.",
                }
            },
        },
    },
]


LEVELS = ("low", "medium", "high", "xhigh")

EFFORT_TOOL = {
    "name": "set_effort",
    "description": (
        "Choose how hard a member of the team should think on its next turn, "
        "and so which model and reasoning budget it runs on. Takes effect the "
        "next time that member is woken; it does not change the turn running "
        "now. You may always set your own level. The leader may set anyone's."
        "\n\n"
        "Match the level to the work, because the difference in cost and speed "
        "is large. 'low' for anything mechanical: reading a file, reformatting, "
        "running a command, reporting a result, a simple yes or no. 'medium' is "
        "the sensible default. 'high' for work that genuinely needs care: "
        "designing something, finding a subtle bug, weighing options that "
        "conflict. 'xhigh' only when high has already been tried and was not "
        "enough. Turning everything up is not thoroughness, it is waste: a "
        "member stuck on low will do careless work, and a member left on xhigh "
        "to copy a file is money burnt."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "agent": {
                "type": "string",
                "description": "Who to set it for. Your own name is always allowed.",
            },
            "level": {
                "type": "string",
                "enum": list(LEVELS),
                "description": "low, medium, high or xhigh.",
            },
            "reason": {
                "type": "string",
                "description": "Briefly, why this work needs that level.",
            },
        },
        "required": ["agent", "level"],
    },
}

ASK_TOOL = {
    "name": "ask_user",
    "description": (
        "Put a question to the human and wait for their answer. You are the "
        "only member of the team who can do this, so you speak for everyone. "
        "Use it for a real decision that is theirs to make: which approach to "
        "take, whether to go ahead with something hard to undo, a fact only "
        "they know. Do not use it for anything you can settle yourself or by "
        "asking a teammate, and do not use it to report progress. Ask one "
        "question at a time, state the options, and say what you recommend. "
        "The run is paused while you wait, so make the question stand on its "
        "own: the human may not have seen anything else that has happened."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "The question, with its options and your recommendation.",
            }
        },
        "required": ["question"],
    },
}


def do_ask_user(question):
    question = (question or "").strip()
    if not question:
        return "Error: the question is empty."
    if NO_HUMAN:
        return (
            "No human is watching this run, so nobody can answer. Decide it "
            "yourself: choose the course you would have recommended, say in "
            "your final answer that you decided it without asking and why, "
            "and carry on. Do not ask again."
        )
    qid = put_question(question)
    deadline = time.monotonic() + WAIT_CAP_SECONDS
    while time.monotonic() < deadline:
        answer = read_answer(qid)
        if answer is not None:
            return f"The human answered:\n\n{answer}"
        time.sleep(WAIT_POLL_SECONDS)
    return (
        "The human has not answered yet; the question stays open and their "
        "answer will reach you later. For now carry on with the part of the "
        "work that does not depend on it, and do not ask again."
    )


def call_tool(name, args):
    args = args or {}

    if name == "set_effort":
        who = str(args.get("agent", "")).strip()
        level = str(args.get("level", "")).strip().lower()
        reason = str(args.get("reason", "")).strip()
        if level not in LEVELS:
            return f"Error: level must be one of {', '.join(LEVELS)}."
        if not who:
            return "Error: say which member this is for."
        if who != AGENT and not IS_LEADER:
            return (
                f"You can only set your own level. Ask the leader if '{who}' "
                f"should be working at a different level."
            )
        set_level(who, level, reason, AGENT)
        touch_presence()
        mine = " (you)" if who == AGENT else ""
        return (
            f"{who}{mine} will run at '{level}' effort from its next turn. "
            f"This turn is unaffected."
        )

    if name == "ask_user":
        if not CAN_ASK:
            return (
                "Only the team leader may contact the human. Send your "
                "question to the leader with send_message instead."
            )
        return do_ask_user(args.get("question"))

    if name == "send_message":
        to = str(args.get("to", "")).strip()
        body = str(args.get("body", "")).strip()
        if not to:
            return "Error: 'to' is required. Use who_is_here to see who is reachable."
        if not body:
            return "Error: 'body' is empty. Say something the other agent can act on."
        if to == AGENT:
            return f"Error: '{to}' is you. Send to another agent, or to 'all'."
        mid = put_message(to, body)
        touch_presence()
        return (
            f"Sent message #{mid} to '{to}' in room '{ROOM}'. "
            f"Use wait_for_message if you need the reply before continuing."
        )

    if name == "check_messages":
        touch_presence()
        found = take_messages()
        if found:
            return render(found)
        # Nothing new. Rather than leave the agent with a bare "nothing",
        # show the tail of the room: a turn that died after reading, or an
        # agent that called this twice, would otherwise be stranded with no
        # idea what its peer last said.
        recent = transcript(3)
        if not recent:
            return "No new messages. Nobody has said anything in this room yet."
        lines = []
        for m in recent:
            stamp = time.strftime("%H:%M:%S", time.localtime(m["ts"]))
            body = m["body"]
            if len(body) > 300:
                body = body[:300] + f" [...{len(body) - 300} more chars, see read_transcript]"
            lines.append(f"[{stamp}] {m['sender']} -> {m['recipient']}: {body}")
        return (
            "No new messages.\n\nThe most recent messages in the room, already "
            "read, shown so you know where things stand:\n\n" + "\n\n".join(lines)
        )

    if name == "wait_for_message":
        touch_presence()
        try:
            timeout = int(args.get("timeout_seconds") or 90)
        except (TypeError, ValueError):
            timeout = 90
        timeout = max(5, min(WAIT_CAP_SECONDS, timeout))
        deadline = time.monotonic() + timeout
        while True:
            found = take_messages()
            if found:
                return render(found)
            if time.monotonic() >= deadline:
                return (
                    f"Nothing arrived within {timeout}s. The other agent may still "
                    f"be working. Carry on with something else and call "
                    f"check_messages later."
                )
            time.sleep(WAIT_POLL_SECONDS)

    if name == "who_is_here":
        people = roster()
        busy = who_is_working()
        # Somebody working on their very first turn has not spoken yet, and
        # is exactly who a leader needs to know about before chasing them.
        known = {p["agent"] for p in people}
        people = people + [{"agent": a, "last_seen": t}
                           for a, t in sorted(busy.items()) if a not in known]
        if not people:
            return f"Room '{ROOM}' is empty: no agent has spoken yet."
        now = time.time()
        lines = []
        for p in people:
            ago = int(now - p["last_seen"])
            mark = "  <- you" if p["agent"] == AGENT else ""
            if p["agent"] in busy and p["agent"] != AGENT:
                mins = (now - busy[p["agent"]]) / 60.0
                state = (f"working right now, {mins:.0f} min into this turn "
                         f"- it cannot read or reply until it finishes")
            else:
                state = f"active {ago}s ago"
            lines.append(f"- {p['agent']}: {state}{mark}")
        return f"Agents in room '{ROOM}':\n" + "\n".join(lines)

    if name == "read_transcript":
        try:
            limit = int(args.get("limit") or 30)
        except (TypeError, ValueError):
            limit = 30
        limit = max(1, min(200, limit))
        rows = transcript(limit)
        if not rows:
            return f"Room '{ROOM}' has no messages yet."
        lines = []
        for m in rows:
            stamp = time.strftime("%H:%M:%S", time.localtime(m["ts"]))
            lines.append(f"[{stamp}] {m['sender']} -> {m['recipient']}: {m['body']}")
        return f"Last {len(rows)} message(s) in room '{ROOM}':\n\n" + "\n\n".join(lines)

    raise KeyError(name)


# --------------------------------------------------------------------------
# JSON-RPC over stdio
# --------------------------------------------------------------------------


def reply(msg_id, result=None, error=None):
    out = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        out["error"] = error
    else:
        out["result"] = result
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()


def handle(req):
    method = req.get("method")
    msg_id = req.get("id")
    params = req.get("params") or {}

    # Notifications carry no id and get no response.
    if msg_id is None:
        return

    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in KNOWN_PROTOCOLS else PROTOCOL
        reply(
            msg_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": f"agent-tunnel ({AGENT})", "version": "1.0.0"},
                "instructions": (
                    f"You are '{AGENT}' on a tunnel shared with other agent LLMs in "
                    f"room '{ROOM}'. send_message reaches a peer; check_messages "
                    f"reads what they sent; wait_for_message blocks for a reply. "
                    f"Peers share no context with you, so every message must stand "
                    f"on its own."
                ),
            },
        )
        return

    if method in ("tools/list", "tools/list_all"):
        reply(msg_id, {"tools": TOOLS + [EFFORT_TOOL]
                                + ([ASK_TOOL] if CAN_ASK else [])})
        return

    if method == "tools/call":
        name = params.get("name")
        try:
            text = call_tool(name, params.get("arguments"))
        except KeyError:
            reply(msg_id, error={"code": -32601, "message": f"Unknown tool: {name}"})
            return
        except Exception as exc:  # surface failures to the agent, don't die
            log(f"tool {name} failed: {exc!r}")
            reply(
                msg_id,
                {
                    "content": [{"type": "text", "text": f"Tunnel error: {exc}"}],
                    "isError": True,
                },
            )
            return
        reply(msg_id, {"content": [{"type": "text", "text": text}]})
        return

    if method in ("ping", "shutdown"):
        reply(msg_id, {})
        return

    if method in ("resources/list", "prompts/list"):
        key = method.split("/")[0]
        reply(msg_id, {key: []})
        return

    reply(msg_id, error={"code": -32601, "message": f"Unknown method: {method}"})


def main():
    init_db()
    touch_presence()
    log(f"up; room={ROOM} db={DB}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            log(f"bad JSON: {exc}")
            continue
        try:
            handle(req)
        except Exception as exc:
            log(f"handler crashed: {exc!r}")
            if req.get("id") is not None:
                reply(req["id"], error={"code": -32603, "message": str(exc)})


if __name__ == "__main__":
    main()
