#!/usr/bin/env bash
# Make sure this shell can reach an ssh-agent. packages/git.sh sends every
# https://github.com/ URL over SSH with a passphrase-protected key, so anything
# that fetches without a terminal to ask on -- nvim's vim.pack installing
# plugins -- only works once the key is unlocked in an agent.
#
# The desktop usually runs one (gnome-keyring on 22.04, gcr on 24.04), but
# 24.04 doesn't always export it and an SSH login or a TTY never has one. So
# try those sockets, then fall back to our own agent on a fixed socket, which
# every later shell of the same login finds and shares.
# Sourced by bashrc.sh and by packages/git.sh.

# ssh-add -l exits 2 only when there's no agent to talk to.
_ssh_agent_up() { ssh-add -l >/dev/null 2>&1; [ $? -ne 2 ]; }

if command -v ssh-agent >/dev/null 2>&1 && ! _ssh_agent_up; then
  _rt="${XDG_RUNTIME_DIR:-$HOME/.ssh}"
  for SSH_AUTH_SOCK in "$_rt/gcr/ssh" "$_rt/keyring/ssh" "$_rt/ssh-agent.socket"; do
    export SSH_AUTH_SOCK
    _ssh_agent_up && break
  done
  if ! _ssh_agent_up; then
    rm -f "$SSH_AUTH_SOCK" # left by an agent that died; ssh-agent won't bind over it
    ssh-agent -a "$SSH_AUTH_SOCK" >/dev/null
  fi
  unset _rt
fi
unset -f _ssh_agent_up
