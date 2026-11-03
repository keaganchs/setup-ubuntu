#!/usr/bin/env bash
# Split a pane, keeping it where it is: same directory, and when the pane is
# running ssh, the new pane runs ssh to the same host and cds to the directory
# the remote shell is in. That directory comes from #{pane_path}, which the
# remote shell sets with an OSC 7 escape on each prompt (bash/prompt.sh); a
# remote without it gets its home directory.
#
#   split.sh -h|-v <pane_id>
set -uo pipefail
flag="$1" pane="$2"

field() { tmux display -p -t "$pane" "$1"; }
local_dir="$(field '#{pane_current_path}')"

ssh_pid=""
[ "$(field '#{pane_current_command}')" = ssh ] &&
  ssh_pid="$(pgrep -x -P "$(field '#{pane_pid}')" ssh | head -n1)"
if [ -z "$ssh_pid" ]; then
  exec tmux split-window "$flag" -t "$pane" -c "$local_dir"
fi

# The original ssh's options and destination, without any remote command it
# was given (that would run again, ahead of the cd).
mapfile -d '' argv < "/proc/$ssh_pid/cmdline"
args=()
i=1
while [ "$i" -lt "${#argv[@]}" ]; do
  a="${argv[$i]}"
  args+=("$a")
  i=$((i + 1))
  case "$a" in
    -[BbcDEeFIiJLlmOoPpQRSWw]) args+=("${argv[$i]}"); i=$((i + 1)) ;; # option with a value
    -*) ;;
    *) break ;; # the destination
  esac
done

# pane_path is file://<host><path>. A host matching this machine means the
# remote never reported a directory and this is the local shell's, from before
# ssh started.
path="$(field '#{pane_path}')"
host="${path#file://}" host="${host%%/*}"
remote_dir=""
if [ "${path#file://}" != "$path" ] && [ "$host" != "$(hostname -s)" ]; then
  remote_dir="/${path#file://*/}"
fi

if [ -n "$remote_dir" ]; then
  exec tmux split-window "$flag" -t "$pane" -c "$local_dir" \
    ssh -t "${args[@]}" "cd $(printf %q "$remote_dir") 2>/dev/null; exec \"\$SHELL\" -l"
fi
exec tmux split-window "$flag" -t "$pane" -c "$local_dir" ssh "${args[@]}"
