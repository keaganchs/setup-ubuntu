# Agent skills

Personal skills for Claude Code. `install.sh` copies this folder to
`~/.claude/skills`, where Claude Code finds them in every project.

Each skill is a folder with a `SKILL.md` (YAML front matter with `name` and
`description`, then the instructions), plus any scripts or references it uses:

    my-skill/
      SKILL.md
