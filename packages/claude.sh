#!/usr/bin/env bash
# Claude Code, via Anthropic's native installer: the binary goes in
# ~/.local/share/claude with a launcher at ~/.local/bin/claude (on PATH from
# bash/exports.sh), no root needed. It updates itself, so an installed copy is
# left alone.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../lib/common.sh"

has claude && { log "claude already installed"; exit 0; }
[ -x "$HOME/.local/bin/claude" ] && { log "claude already installed"; exit 0; }

log "installing Claude Code"
curl -fsSL https://claude.ai/install.sh | bash
