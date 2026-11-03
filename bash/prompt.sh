#!/usr/bin/env bash

# user@host:cwd (git branch)$
_git_branch_ps1() {
  local branch
  branch="$(git branch --show-current 2>/dev/null)" || return 0
  [ -n "$branch" ] && printf ' (%s)' "$branch"
}

PS1='\[\033[1;32m\]\u@\h\[\033[0m\]:\[\033[1;34m\]\w\[\033[0;33m\]$(_git_branch_ps1)\[\033[0m\]\$ '

# Report the working directory (OSC 7) with each prompt. tmux keeps it as
# #{pane_path}, which is how splitting a pane that is ssh'd somewhere opens the
# new pane in the same remote directory (config/tmux/scripts/split.sh). On a
# server without these dotfiles, append this line to its ~/.bashrc.
PS1+='\[\e]7;file://\h$PWD\e\\\]'
