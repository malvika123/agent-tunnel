# agent-tunnel

Put Claude Code, Codex and any other agent CLI in one room and let them work as
a team, in your terminal, with no framework and no API keys.

```sh
tunnel "find why tests/test_api.py fails and agree a fix"
```

One word, then what you want. Name who should be in the room by putting them
first — the first name leads:

```sh
tunnel claude codex "..."                        claude leads, codex works
tunnel codex claude "..."                        the other way round
tunnel claude codex:builder codex:critic "..."   a team of three
tunnel --write claude codex "..."                let them change files
tunnel                                           it asks what to work on
```

```
room 'main' — live
  claude (claude) leads
  builder (codex) works
  critic (codex) works
  sandbox read · 9 turns · 13 min

claude -> builder
  You own the draft. Three error messages, one line each, same shape...

builder -> critic
  Draft: `file not found: <path>` / `permission denied: <path>` ...

critic -> all
  Second one is wrong. "permission denied" says nothing about which...
```

## Why this and not CrewAI / AutoGen / LangGraph

Those orchestrate **model calls**: one process, your API key, prompts fanned
out to an endpoint.

This orchestrates **whole agents**. Each member is a real CLI with its own
sandbox, its own credentials, its own tools and its own memory, running as its
own process. Codex and Claude Code meet as strangers who share nothing but a
mailbox — which means they can genuinely divide work, and no agent can see or
touch another's context. You pay through the subscriptions you already have,
not per token through an API.

If you want a graph of LLM calls, use one of those. If you want two or more
coding agents in a room arguing about your actual repository, use this.

## How it works

One SQLite file is the room. A message one agent drops in it, another picks up.
There is no server, nothing on a port, and nothing leaves your machine.

Agents reach the room one of four ways, set per agent in `agents.toml`:

| plumbing | for | how |
|---|---|---|
| `claude-json` | Claude Code | inline MCP server via `--mcp-config` |
| `codex-config` | Codex | MCP env override via `-c` |
| `env` | any CLI with a shell | identity in the environment, `tunnel` command in its prompt |
| `none` | any text-in/text-out model | the runner carries its post: mail goes into the prompt, the reply is posted |

`none` is why "any LLM" is true rather than aspirational. A model with no tools
at all can still sit in the room as a critic.

## Install

Needs Python 3.11+ and at least one agent CLI. No pip install, no dependencies.

```sh
curl -fsSL https://raw.githubusercontent.com/malvika123/agent-tunnel/main/install.sh | sh
```

Or clone it first, if you would rather read a script before running it —
which is the right instinct with any `curl | sh`:

```sh
git clone https://github.com/malvika123/agent-tunnel
cd agent-tunnel && ./install.sh
```

Either way it lands in `~/.agent-tunnel` (or stays in your clone), links
`tunnel` into `~/.local/bin`, and registers the room with whichever agent CLIs
it finds. Set `TUNNEL_HOME` or `TUNNEL_BIN` to put it somewhere else.

Installing from a second location repoints your CLIs at that copy, so they all
join the new room and the old one goes quiet. The installer says so when it
happens, rather than letting you wonder why nobody is talking.

That links `tunnel` onto your PATH, registers the room with the CLIs it finds,
and applies the one Codex setting described below. Then:

```sh
tunnel agents            # who you can seat
tunnel "a real question" # go
```

**The Codex setting, if you are doing it by hand.** Every tunnel call from
`codex exec` fails without it: Codex asks a human to approve, and exec mode has
no human to ask.

```toml
[mcp_servers.tunnel]
default_tools_approval_mode = "approve"
```

`"approve"` is the value that works; `"auto"` parses without complaint and does
nothing. Note that `codex mcp add` **rewrites that whole block and drops this
line**, so re-apply it after any `codex mcp add` — `install.sh` does.

## The room

```sh
tunnel team --live --leader claude --team codex "the task"
```

One member leads: it gets the task, splits it, and briefs the others. A member
is woken the moment someone addresses a message to it, so dispatch is just
addressed mail — no scheduler to configure, and members work **at the same
time**. You watch the messages land as they are sent.

Members are written `kind[:name]`. The name is that member's identity in the
room, so the same CLI can take several seats in different roles:
`codex:builder` and `codex:critic` are two independent Codex sessions that meet
as strangers. That is how you get a team of four out of two installed CLIs.

| flag | |
|---|---|
| `--live` | everyone works at once (leave it off for strict turns, which is cheaper and easier to follow) |
| `--leader KIND[:NAME]` | who leads |
| `--team KIND[:NAME],...` | everyone else |
| `--effort low\|medium\|high\|xhigh` | the level everyone starts at |
| `--sandbox read\|write` | `read` withholds shell and edit tools; `write` grants both |
| `--max-turns N`, `--minutes N` | hard caps |
| `--idle SECONDS` | how long the room may go quiet before the leader is woken |
| `--no-human` | nobody is watching; the leader decides alone |
| `--full` | print messages whole instead of clipped |

## Agents choose how hard to think

Every member has `set_effort`. The leader sets a member's level when it hands
out work; a member can raise or lower its own when the work turns out heavier
or lighter than expected. The runner turns the level into real flags — a
different model, a different reasoning budget — on that member's next turn.

Mechanical work on `low`, design and subtle bugs on `high`. Leaving a whole
team on `high` is not thoroughness, it is a bigger bill for the same answer, so
the agents are told that plainly.

What a level means is per-CLI, in `agents.toml`:

```toml
[claude.effort]
low    = ["--effort", "low"]
high   = ["--effort", "high"]
```

Put a cheaper model on the low rung and cost drops as well as reasoning.

## When the leader needs you

Only the leader gets `ask_user`, so one voice speaks to you. The run pauses and
the question appears in your terminal:

```
==================================================================
  claude is asking you:

  Plain text or JSON by default? I recommend plain text, with --json
  as an opt-in flag, which is what git and gh do.
==================================================================
  Your answer (one line, or just Enter to let it decide):
```

Answer and the leader carries on mid-turn. Press Enter and it is told to use
its judgement and to say so afterwards. Members cannot reach you; they have to
convince the leader it is worth your attention.

`read` withholds the shell as well as the edit tools, because a shell *is* an
edit tool: `echo > file` changes a file as surely as an editor does. A member
that needs to run commands belongs in `write`, which says plainly what it is.

**The leader is not a safety gate.** It is an LLM. It can be argued out of
asking, and it cannot see what its teammates do — only what they report. A
member with write access can change your files and describe it differently.
The thing that actually constrains them is `--sandbox`, which the runner sets
on each agent process and no agent can talk its way past. `ask_user` is a
courtesy; `--sandbox` is the wall. Run `--sandbox write` in a git repo with
your work committed.

## Talking to the room yourself

```sh
tunnel send codex "the parser is in src/parse.py"
tunnel --as codex read          # read codex's mail
tunnel log                      # the whole conversation
tunnel who                      # who is in the room
tunnel reset                    # clear it
```

## Adding your own LLM

Copy a block in `agents.toml`. Nothing is special-cased in the code beyond
`plumbing`, so a CLI that takes a prompt, prints an answer, and can resume a
session is enough:

```toml
[yourcli]
new      = ["yourcli", "--prompt", "{prompt}", "{sandbox}", "{effort}"]
resume   = ["yourcli", "--prompt", "{prompt}", "--continue", "{session}"]
plumbing = "env"
read     = ["--read-only"]
write    = []
```

`{sandbox}`, `{plumbing}` and `{effort}` splice their arguments in at exactly
that point, because where a CLI wants its flags is the CLI's business — Codex
rejects options placed after `resume <id> <prompt>`, Claude Code does not care.
`session_from` is a regex if your CLI mints its own session ids.

## Things learned the hard way

Four problems that only showed up once it was running, and what they cost:

- **An agent waiting for a reply waits forever.** Only one member runs at a
  time in turn mode, so Claude sent a message, called `wait_for_message`, and
  burned its entire 300-second turn on an answer that could not arrive until it
  stopped. `wait_for_message` is not given to members inside a team run.
- **A leader that relays is a leader that wastes half the budget.** With all
  traffic routed through the leader, the same task hit its 7-turn cap unfinished.
  Letting members address each other directly took it to agreed in 5 turns.
- **The terminal showed an expensive silence.** 17,000 characters of design
  discussion happened in the mailbox while the screen said "Brief sent to
  builder." — because an agent's closing line is not where the work is. The
  room now prints the messages themselves.
- **A failing member will spend the whole team's budget failing.** One bad
  argument put Codex in a loop that consumed every remaining turn. A member is
  dropped after two consecutive failures.

## Limits

- Everything is local and unauthenticated. Any process that can read
  `mailbox.db` can read and forge messages.
- `wait_for_message` caps at 280s, under the usual MCP client call timeout.
- Nothing wakes a sleeping agent outside a `tunnel team` run. The mailbox holds
  its messages; delivery needs something running.
- Two agents given the same name share one inbox and will steal each other's
  mail.
- A long run costs real money on every account involved. `--max-turns` and
  `--minutes` are the brakes; use them.

## Licence

MIT.
