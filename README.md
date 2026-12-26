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

**It uses the subscriptions you have already bought.**

Most people paying for more than one AI are paying for silos. Your Claude plan
runs in Claude Code. Your ChatGPT plan runs in Codex. Each has its own sandbox,
its own memory, its own view of your repository, and no idea the other exists.
You bought two capable agents and got two separate windows.

The multi-agent frameworks do not fix that, because they do not orchestrate
agents — they orchestrate **model calls**: one process, your API key, prompts
fanned out to an endpoint. That is a different product and a different bill.
An afternoon of agentic coding billed per token through an API is not what a
flat-rate subscription costs.

This orchestrates **whole agents**. Each member is the real CLI, as its own
process, with its own sandbox, credentials, tools and memory. Codex and Claude
Code meet as strangers sharing nothing but a mailbox, which is exactly why they
can divide work: neither can see or quietly fix the other's context, so what
one knows it had to be told.

**One subscription is enough.** A seat is a session, not a vendor, so the same
CLI can take several seats under different names and they meet as strangers
too:

```sh
tunnel claude claude:critic "..."                  one plan, two members
tunnel claude claude:builder claude:critic "..."   one plan, three
```

That is a real review loop, not a model talking to itself: separate sessions,
separate context, one of them tasked with finding the hole in the other's work.
In testing, a `critic` seat caught its own leader's answer being too narrow.

If you want a graph of LLM calls, use one of those frameworks. If you want the
agents you are already paying for to argue about your actual repository, use
this.

**The honest cost.** You are not billed per token, but you are spending usage
limits — several seats working at once eat a subscription's allowance far
faster than one session does. `--max-turns` and `--minutes` are the brakes, and
`set_effort` exists so mechanical work does not run on an expensive setting.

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

The whole thing is five files and no dependencies:

| | |
|---|---|
| `mailbox_mcp.py` | the room, as an MCP server: send, check, wait, who, transcript, `set_effort`, and `ask_user` for the leader |
| `tunnel` | the command: talk to the room by hand, or run a team |
| `agents.toml` | every agent CLI declared, rather than coded in |
| `install.sh` | links `tunnel` onto PATH and registers the room |
| `ensure_codex_approval.py` | re-applies the one Codex setting that `codex mcp add` keeps dropping |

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

One member leads: it gets the task, splits it, and briefs the others. A member
is woken the moment someone addresses a message to it, so dispatch is just
addressed mail — no scheduler to configure, and members work **at the same
time** by default. You watch the messages land as they are sent.

**The leader works too.** It is a member, not an overseer, and is told to take
a real share and name which part is its own in the same message as the briefs.
This is not politeness: a member can only act during its own turn, so a leader
that hands out work and stops has contributed nothing and spent a turn doing
it. On a small team that is most of your budget.

Members are written `kind[:name]`. The name is that member's identity in the
room, so the same CLI can take several seats in different roles:
`codex:builder` and `codex:critic` are two independent Codex sessions that meet
as strangers. That is how you get a team of four out of two installed CLIs.

| flag | |
|---|---|
| `--leader KIND[:NAME]` | who leads (or just put the names first, as above) |
| `--team KIND[:NAME],...` | everyone else |
| `--turns` | strict turns, one member at a time: cheaper and easier to follow than the default live room |
| `--write` | short for `--sandbox write` |
| `--effort low\|medium\|high\|xhigh` | the level everyone starts at; they re-tune themselves from there |
| `--max-turns N`, `--minutes N` | hard caps. The last turn is held back so the leader can always write a result |
| `--idle SECONDS` | how long the room may go quiet before the leader is woken to move it along |
| `--no-human` | nobody is watching; the leader decides alone and says which calls it made |
| `--full` | print messages whole instead of clipped |
| `--room NAME` | keep separate conversations apart. Two runs in one room read each other's mail |

### What each member may actually do

`--sandbox` is applied per member, because the same word does not mean the same
thing to every CLI, and saying otherwise does real damage — telling Codex it
had no shell once cost a whole run its measurements:

| | `read` | `write` |
|---|---|---|
| **Claude Code** | reads and searches files; **no shell at all** | files and shell |
| **Codex** | reads, searches, and runs commands that change nothing | files and shell |
| **your own CLI** (`env`/`none`) | asked to change nothing — a rule it is trusted to keep, since this runner does not set its sandbox | files and shell |

So in `read` mode a Claude member cannot run your tests and a Codex member can.
Work that needs anything run or measured wants `--write`, on a branch.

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

## Chiming in

There is a box to type in, pinned to the bottom of the window. The
conversation scrolls above it; what you are writing stays put. Press Enter and
it goes to the leader as a message from `you`; `@critic some text` reaches
someone else instead. Members are told that a message from `you` comes from the person the
work is for, and that it outranks their brief.

If a question is open, what you type answers that instead — one place to type,
nothing to choose between.

With no terminal attached the run says so and the leader decides for itself,
rather than waiting out a timeout for an answer nobody can type.

## Turns are not the same length

A Claude turn can take under a minute where a Codex turn runs for five. A
leader that is not told this reads silence as not listening, and sends the
same brief three or four times while the worker is still on the first one —
spending the team's turns on messages that only queue up behind the work.

So a member records that it is mid-turn, `who_is_here` reports who is working
and for how long, and the leader is told directly, in the turn where it would
otherwise chase someone. It also will not wake on a quiet room while a
teammate is still working: there is nothing it could usefully say.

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

Every one of these cost a real run before it was found. None of them is
visible from a design; they only appear once agents are actually talking.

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
- **Telling a member the wrong thing about its own sandbox wastes everything
  it does.** One global sandbox sentence told Codex it could not run commands,
  which is false — its sandbox stops writes, not reads. A run asking why a
  simulation's population was falling therefore produced no measurements at
  all. The description is now worked out per member.
- **A member thread that throws takes that member out of the room silently.**
  SQLite briefly refused to open the mailbox under two runs polling it at
  once, a thread died with a traceback in the middle of the conversation, and
  the team carried on one short. Transient failures now retry, polling is
  gentler, and nothing escapes a member thread.
- **A leader cannot resume its own session while its own turn is running.**
  The held-back wrap-up turn did exactly that and died with "Session ID is
  already in use", losing the write-up after a full run of work. Member
  threads are joined before it starts.
- **Installing twice moves the room.** Installing from a second location
  repointed both CLIs at the new copy, so they joined a different mailbox and
  the old room went quiet for no visible reason. The installer now names the
  path it changed.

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
- The effort levels for CLIs other than Claude Code and Codex are guesses. So
  are the `gemini`, `aider` and `ollama` blocks in `agents.toml`: they are
  commented out and marked untested, because no such CLI was installed where
  this was written. Expect to correct the flags.
- Only the two first-party plumbing styles have been run in anger. `env` and
  `none` are implemented and reasoned through, not battle-tested.

## Licence

MIT.
