# Agent skills

Personal skills for Claude Code. `install.sh` copies this folder to
`~/.claude/skills`, where Claude Code finds them in every project.

Each skill is a folder with a `SKILL.md` (YAML front matter with `name` and
`description`, then the instructions), plus any scripts or references it uses:

    my-skill/
      SKILL.md

Skills copied from elsewhere, and the commit to diff against when updating:

- `freecad/` — https://github.com/SalvatoreMastrangelo/freecad_skill @ `6e11e19`,
  plus one local fix: `scripts/install.py` pins `mcp<2` (its bridge fails to start
  on mcp 2.x). Keep it when updating, unless upstream has fixed it.
