#!/bin/sh
# Put `tunnel` on your PATH and register the room with the CLIs you have.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
BIN="${HOME}/.local/bin"
mkdir -p "$BIN"
ln -sf "$HERE/tunnel" "$BIN/tunnel"
echo "linked $BIN/tunnel -> $HERE/tunnel"

case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "NOTE: $BIN is not on your PATH. Add it to your shell profile:"
     echo "      export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac

if command -v claude >/dev/null 2>&1; then
  claude mcp add tunnel -s user -e TUNNEL_AGENT=claude -- \
    python3 "$HERE/mailbox_mcp.py" >/dev/null 2>&1 \
    && echo "registered the room with claude" \
    || echo "claude already knows the room"
fi

if command -v codex >/dev/null 2>&1; then
  codex mcp add tunnel --env TUNNEL_AGENT=codex -- \
    python3 "$HERE/mailbox_mcp.py" >/dev/null 2>&1 \
    && echo "registered the room with codex" \
    || echo "codex already knows the room"
  # Must run after `codex mcp add`: that rewrites the block and drops this.
  python3 -I "$HERE/ensure_codex_approval.py"
fi

echo
echo 'Done. Try:  tunnel "find why the tests fail"'
