# For agents

You are reading this because you were handed this repository's URL and asked to
install it. Everything below is non-interactive; nothing here will ever wait on
a human.

## Install

```bash
git clone https://github.com/SalvatoreMastrangelo/freecad_skill ~/.claude/skills/freecad
python3 ~/.claude/skills/freecad/scripts/install.py --json
```

Run it from anywhere. It is idempotent — re-running is the correct response to
almost any failure you have just fixed.

**Read the exit code, then the JSON.**

- `0` — done. `live_session_ready: true` means Claude can drive an open FreeCAD
  window; `headless_ready: true` means it can build and export without a GUI.
- `1` — at least one step failed. Each entry in `steps` has `ok: false` and a
  `detail` naming the fix. Apply it and re-run.

The last step builds a Ø10 × 10 mm cylinder in FreeCAD and checks the volume
against 785.398 mm³, so a `0` exit is evidence the toolchain works end to end,
not just that files exist.

## If FreeCAD itself is missing

```bash
python3 ~/.claude/skills/freecad/scripts/install.py --install-freecad --json
```

On Linux that downloads the **current official AppImage** from FreeCAD's own
releases (~800 MB), checks it against the SHA256 published beside it, and drops
a `freecad` wrapper in `~/.local/bin`. No root, no package manager. On macOS it
uses the Homebrew cask.

**Do not reach for `sudo apt install freecad` instead.** Distro packages are
often years behind: Ubuntu 22.04 and its derivatives still ship **0.19.2**,
which predates every 1.x API this skill uses, and it installs without warning.
The installer enforces the 1.0 floor and will fail the `freecad` step with the
version it found rather than let you discover this halfway through a model. If
your distro's candidate really is 1.0+ (`apt-cache policy freecad`), the package
is fine — the installer falls back to it if the AppImage cannot be fetched, and
version-checks the result either way.

If FreeCAD lives somewhere unusual — an AppImage, a bundle — point at it instead
of installing anything:

```bash
FREECAD_BIN=/path/to/FreeCAD.AppImage python3 ~/.claude/skills/freecad/scripts/install.py --json
```

## Scoping and sandboxes

| Goal | How |
| --- | --- |
| Skill for one project, not the whole machine | Clone to `<repo>/.claude/skills/freecad` and run the installer from there. |
| No network, no GUI, no MCP | `--headless-only`. FreeCAD + this skill is a complete offline CAD toolchain. |
| Do not touch Claude Code's config | `--skip-mcp-register`. |
| Install the addon/bridge somewhere else | `FREECAD_MOD_DIR=... FREECAD_MCP_DIR=...` — both honoured by the installer and the patcher. |

## Verify without changing anything

```bash
python3 ~/.claude/skills/freecad/scripts/install.py --check --json
python3 ~/.claude/skills/freecad/scripts/fcsession.py status     # is a live FreeCAD answering?
```

## Two things worth knowing before you debug anything

1. **The patches are load-bearing.** Upstream mutates the FreeCAD document from
   a socket worker thread, which kills the process the first time Claude creates
   one. If FreeCAD starts dying mid-call, an upstream update has reverted them:
   `python3 scripts/apply_patches.py && python3 scripts/fcsession.py restart`.
2. **`execute_python` reports failure with `"success": true`.** The envelope
   only says the round trip worked. A result string beginning
   `Python execution error:` is a failure — check for it rather than trusting
   the flag. More traps of this kind, all verified in practice:
   [`references/lessons-learned.md`](references/lessons-learned.md).

Full manual procedure, per-platform notes and troubleshooting:
[INSTALL.md](INSTALL.md).
