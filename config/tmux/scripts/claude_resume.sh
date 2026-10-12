#!/usr/bin/env bash
# What tmux-resurrect runs in place of `claude` in a restored pane
# (@resurrect-processes in tmux.conf): reopen the conversation this pane had
# open at the last save, as recorded by resurrect_save.sh, or the most recent
# one in this directory if none was recorded.
set -uo pipefail

RESURRECT="$HOME/.config/tmux/plugins/tmux-resurrect/scripts"
# shellcheck source=/dev/null
source "$RESURRECT/variables.sh"
# shellcheck source=/dev/null
source "$RESURRECT/helpers.sh"

pos="$(tmux display-message -p -t "${TMUX_PANE:-}" '#{session_name}:#{window_index}.#{pane_index}')"
sid="$(awk -F'\t' -v p="$pos" '$1 == p { print $2; exit }' "$(resurrect_dir)/claude_sessions" 2>/dev/null)"

if [ -n "$sid" ]; then
  exec claude --resume "$sid"
fi
exec claude --continue
