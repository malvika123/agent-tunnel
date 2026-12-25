#!/bin/sh
# Install agent-tunnel.
#
# From the internet:
#   curl -fsSL https://raw.githubusercontent.com/malvika123/agent-tunnel/main/install.sh | sh
#
# Or from a clone, which lets you read everything first:
#   git clone https://github.com/malvika123/agent-tunnel && cd agent-tunnel && ./install.sh
#
# Override where things go with TUNNEL_HOME and TUNNEL_BIN.
set -e

REPO="https://github.com/malvika123/agent-tunnel"
BIN="${TUNNEL_BIN:-$HOME/.local/bin}"
NEEDED="tunnel mailbox_mcp.py agents.toml ensure_codex_approval.py"

# Already beside the files? Install in place. Piped from curl, there is no
# script directory, so fetch a copy instead.
HERE=""
case "$0" in
  */*) CAND=$(cd "$(dirname "$0")" 2>/dev/null && pwd) || CAND=""
       if [ -n "$CAND" ] && [ -f "$CAND/tunnel" ] && [ -f "$CAND/mailbox_mcp.py" ]; then
         HERE="$CAND"
       fi ;;
esac

if [ -z "$HERE" ]; then
  HOME_DIR="${TUNNEL_HOME:-$HOME/.agent-tunnel}"
  echo "fetching agent-tunnel into $HOME_DIR"
  TMP=$(mktemp -d)
  trap 'rm -rf "$TMP"' EXIT
  if command -v git >/dev/null 2>&1; then
    git clone --depth 1 -q "$REPO" "$TMP/src"
    rm -rf "$TMP/src/.git"
  elif command -v curl >/dev/null 2>&1; then
    curl -fsSL "$REPO/archive/refs/heads/main.tar.gz" \
      | (mkdir -p "$TMP/src" && tar xz -C "$TMP/src" --strip-components=1)
  else
    echo "need git or curl to fetch agent-tunnel" >&2
    exit 1
  fi
  for f in $NEEDED; do
    [ -f "$TMP/src/$f" ] || { echo "download is missing $f" >&2; exit 1; }
  done
  mkdir -p "$(dirname "$HOME_DIR")"
  rm -rf "$HOME_DIR"
  mv "$TMP/src" "$HOME_DIR"
  HERE="$HOME_DIR"
fi

python3 -c 'import sys,tomllib; sys.exit(0 if sys.version_info>=(3,11) else 1)' \
  2>/dev/null || {
  echo "need python 3.11 or newer on PATH as python3" >&2
  python3 --version 2>&1 | sed 's/^/  found: /' >&2
  exit 1
}

chmod +x "$HERE/tunnel" "$HERE/mailbox_mcp.py" 2>/dev/null || true
mkdir -p "$BIN"
ln -sf "$HERE/tunnel" "$BIN/tunnel"
echo "linked $BIN/tunnel -> $HERE/tunnel"

case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo
     echo "NOTE: $BIN is not on your PATH. Add this to your shell profile:"
     echo "      export PATH=\"$BIN:\$PATH\"" ;;
esac

# Warn before silently repointing a CLI at a different copy: installing from
# a second location otherwise changes which mailbox the agents join, with
# nothing on screen to say so.
warn_if_moved() {
  old=$(printf '%s' "$2" | grep -oE '/[^ "]*mailbox_mcp\.py' | head -1) || true
  if [ -n "$old" ] && [ "$old" != "$HERE/mailbox_mcp.py" ]; then
    echo "NOTE: $1 pointed at $old"
    echo "      it now points at $HERE/mailbox_mcp.py"
  fi
}

if command -v claude >/dev/null 2>&1; then
  warn_if_moved claude "$(claude mcp get tunnel 2>/dev/null || true)"
  claude mcp remove tunnel -s user >/dev/null 2>&1 || true
  claude mcp add tunnel -s user -e TUNNEL_AGENT=claude -- \
    python3 "$HERE/mailbox_mcp.py" >/dev/null 2>&1 \
    && echo "registered the room with claude ($HERE)" \
    || echo "could not register the room with claude" >&2
fi

if command -v codex >/dev/null 2>&1; then
  warn_if_moved codex "$(codex mcp get tunnel 2>/dev/null || true)"
  codex mcp remove tunnel >/dev/null 2>&1 || true
  codex mcp add tunnel --env TUNNEL_AGENT=codex -- \
    python3 "$HERE/mailbox_mcp.py" >/dev/null 2>&1 \
    && echo "registered the room with codex ($HERE)" \
    || echo "could not register the room with codex" >&2
  # Must run after `codex mcp add`: that rewrites the block and drops this.
  python3 -I "$HERE/ensure_codex_approval.py"
fi

echo
if command -v claude >/dev/null 2>&1 || command -v codex >/dev/null 2>&1; then
  echo 'Done. Try:  tunnel "find why the tests fail"'
else
  echo "Done, but no agent CLI was found. Install at least one, then run"
  echo "this again so the room gets registered with it."
fi
