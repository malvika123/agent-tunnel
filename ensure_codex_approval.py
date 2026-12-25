#!/usr/bin/env python3
"""Make sure Codex auto-approves the tunnel's tools.

Without this, every tunnel call from `codex exec` fails: it asks a human to
approve, and exec mode has no human to ask. `codex mcp add` rewrites the
[mcp_servers.tunnel] block and drops the setting, so this runs after it.

"approve" is the value that works. "auto" parses fine and does nothing.
"""
import os
import re
import sys

LINE = 'default_tools_approval_mode = "approve"'
cfg = os.path.join(os.environ.get("CODEX_HOME") or
                   os.path.expanduser("~/.codex"), "config.toml")

if not os.path.exists(cfg):
    sys.exit(0)

with open(cfg) as fh:
    text = fh.read()

block = re.search(r"^\[mcp_servers\.tunnel\]\s*$", text, re.M)
if not block:
    print("codex does not have a 'tunnel' server yet; nothing to set")
    sys.exit(0)

# Only look inside this server's own block, not the whole file.
start = block.end()
nxt = re.search(r"^\[", text[start:], re.M)
end = start + (nxt.start() if nxt else len(text) - start)
if "default_tools_approval_mode" in text[start:end]:
    print("codex already auto-approves the tunnel's tools")
    sys.exit(0)

with open(cfg, "w") as fh:
    fh.write(text[:block.end()] + "\n" + LINE + text[block.end():])
print(f"set {LINE} in {cfg}")
