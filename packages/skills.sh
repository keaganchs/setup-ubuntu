#!/usr/bin/env bash
# Agent skills from config/claude/skills into ~/.claude/skills, where Claude
# Code loads personal skills from. Re-run to update: changed skills are
# replaced (the old copy kept as *.backup.<stamp>); nothing is ever deleted.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../lib/common.sh"

copy_config "$DOTFILES_DIR/config/claude/skills" "$HOME/.claude/skills"
