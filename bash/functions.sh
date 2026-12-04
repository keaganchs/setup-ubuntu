#!/usr/bin/env bash

# tm: attach to (or create) a tmux session named after the current git repo.
tm() {
  local dir name
  if dir=$(git rev-parse --show-toplevel 2>/dev/null); then
    name=$(basename "$dir")
  else
    dir=$PWD
    name=$dir
  fi
  name=${name//./_}
  name=${name//:/_}

  tmux has-session -t "$name" 2>/dev/null || tmux new-session -ds "$name" -c "$dir"

  if [ -n "$TMUX" ]; then
    tmux switch-client -t "$name"
  else
    tmux attach-session -t "$name"
  fi
}

# tmux resume / tmux r: start tmux and restore the last tmux-resurrect save
# (config/tmux/scripts/resume.sh). Everything else goes straight to tmux. Bare
# `r` is free to take: tmux accepts a command prefix only when it's unambiguous,
# and r would match several.
tmux() {
  case "${1:-}" in
    resume|r) shift; "$HOME/.config/tmux/scripts/resume.sh" "$@" ;;
    *) command tmux "$@" ;;
  esac
}

# clear: drop tmux's scrollback along with the screen. Without this the lines
# are still there in the pane's history -- and, since tmux.conf has resurrect
# capture the pane contents, they'd come back from a save as well.
clear() {
  command clear "$@"
  local rc=$?
  [ -n "${TMUX:-}" ] && tmux clear-history 2>/dev/null
  return "$rc"
}

# Auto-activate ./.venv on cd, and deactivate when leaving the project.
_venv_auto() {
  if [ -n "$VIRTUAL_ENV" ] && [[ "$PWD/" != "$(dirname "$VIRTUAL_ENV")/"* ]]; then
    if declare -F deactivate >/dev/null; then
      deactivate
    else
      unset VIRTUAL_ENV
    fi
  fi
  if [ -z "$VIRTUAL_ENV" ] && [ -f ./.venv/bin/activate ]; then
    # shellcheck disable=SC1091
    . ./.venv/bin/activate
  fi
}

case "${PROMPT_COMMAND:-}" in
  *_venv_auto*) ;;
  "") PROMPT_COMMAND="_venv_auto" ;;
  *)  PROMPT_COMMAND="_venv_auto; $PROMPT_COMMAND" ;;
esac

# vpn [start|stop|status]: the work VPN as a SOCKS proxy on localhost:11080,
# used only by the ssh hosts whose ~/.ssh/config entry has
#   ProxyCommand nc -X 5 -x localhost:11080 %h %p
# ocproxy gives openconnect a userspace network stack instead of a tun device,
# so it needs no root and nothing else on this machine goes through the VPN.
# The server (and any login options) live in ~/.config/vpn/env, outside this
# repo:  VPN_SERVER=vpn.example.com   VPN_OPTS=(--user=me)
#
# _vpn_dedupe drops a line that repeats the one before it: openconnect 8.20
# prints a login form's message on each pass over the form, and a form with a
# group choice gets two. Prompts don't end in a newline, so a partial line is
# passed on once nothing more has arrived for 0.2s.
_vpn_dedupe() {
  local c rest line prev="" rc partial=""
  while IFS= read -r -N 1 c; do
    if [ "$c" = $'\n' ]; then
      line="" rc=0
    else
      IFS= read -r -t 0.2 rest; rc=$?
      line=$c$rest
    fi
    if [ "$rc" -ne 0 ]; then
      printf '%s' "$line" # a prompt (or the last bytes before EOF)
      partial=1
    elif [ -n "$partial" ]; then
      printf '%s\n' "$line" # the end of a line already partly shown
      partial="" prev=""
    elif [ "$line" != "$prev" ]; then
      printf '%s\n' "$line"
      prev=$line
    fi
  done
}
vpn() {
  local env="${XDG_CONFIG_HOME:-$HOME/.config}/vpn/env"
  local pidfile="${XDG_RUNTIME_DIR:-/tmp}/vpn-socks.pid"
  local log="${XDG_RUNTIME_DIR:-/tmp}/vpn.log"
  local port=11080 pid running=
  pid="$(cat "$pidfile" 2>/dev/null)"
  # comm check: after a reboot the pid in a leftover file can be anything.
  [ -n "$pid" ] && [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = openconnect ] && running=1
  case "${1:-start}" in
    start)
      [ -n "$running" ] && { echo "vpn: already up on localhost:$port"; return 0; }
      [ -r "$env" ] || { echo "vpn: create $env with VPN_SERVER=<host>" >&2; return 1; }
      # A subshell, so the env file's variables don't stay in this shell.
      (
        VPN_SERVER="" VPN_OPTS=()
        # shellcheck disable=SC1090
        . "$env"
        [ -n "$VPN_SERVER" ] || { echo "vpn: VPN_SERVER is empty in $env" >&2; exit 1; }
        echo "vpn: connecting to $VPN_SERVER"
        # Asks for the login here, then backgrounds once connected.
        # --useragent: newer Cisco servers answer openconnect's own name with a
        # 404 and fall back to a web login whose OTP step openconnect can't do.
        # >"$log": openconnect 8.20 ignores -q until the login is over and
        # prints its progress to stdout; prompts and errors go to stderr, so
        # only those reach the terminal.
        openconnect --useragent="AnyConnect Linux_64 5.1.14.145" \
          --script-tun --script "ocproxy -D $port" \
          --background --pid-file "$pidfile" "${VPN_OPTS[@]}" "$VPN_SERVER" \
          >"$log" 2> >(_vpn_dedupe >&2)
      ) || { echo "vpn: connection failed (details: $log)" >&2; return 1; }
      echo "vpn: connected, SOCKS proxy on localhost:$port"
      ;;
    stop)
      [ -n "$running" ] || { echo "vpn: not running"; return 0; }
      kill "$pid" && rm -f "$pidfile" && echo "vpn: stopped"
      ;;
    status)
      [ -n "$running" ] && echo "vpn: up, SOCKS proxy on localhost:$port" || { echo "vpn: down"; return 1; }
      ;;
    *) echo "usage: vpn [start|stop|status]" >&2; return 2 ;;
  esac
}
