# FreeCAD Skill for Claude Code

A [Claude Code](https://claude.com/claude-code) **skill** that lets Claude drive
[FreeCAD](https://www.freecad.org) on your machine: build solids and parametric
features, edit open documents, measure and verify geometry, and export STL/STEP.

Everything is local — **no account, no API keys, no network**. It works two ways:
against a live FreeCAD window (so you watch the model appear), or fully headless
through `freecadcmd` for batch jobs.

## How it works

Claude talks to a FreeCAD that is running the AI Copilot workbench, which
listens on a Unix socket that an MCP server bridges to Claude Code. Rather than
pasting long scripts through that channel, the skill ships `scripts/fcbuild.py`
— a geometry library that FreeCAD imports **itself**, so an entire build travels
as one short call.

```
Claude ──MCP──▶ working_bridge.py ──unix socket──▶ AI Copilot (inside FreeCAD)
                                                        │
                                     imports  scripts/fcbuild.py  from this skill
```

For batch work there is no socket at all: `scripts/fcsession.py headless` runs
`freecadcmd` directly, with the same `fcbuild` library.

## Requirements

- [Claude Code](https://docs.claude.com/en/docs/claude-code)
- FreeCAD 1.0+ (tested on 1.1.3)
- Python 3 — this skill needs **no third-party packages**; the client scripts
  use only the standard library
- Headless path: nothing beyond FreeCAD itself
- Live-session path: the [upstream MCP stack](https://github.com/contextform/freecad-mcp)
  (AI Copilot workbench + bridge, `pip install mcp`), registered with Claude
  Code — **plus [the patches](patches/README.md)**, which fix a crash that makes
  it unusable as shipped

## Setup

One command, no prompts, so an agent can do this unsupervised — see
[AGENTS.md](AGENTS.md):

```bash
git clone https://github.com/SalvatoreMastrangelo/freecad_skill ~/.claude/skills/freecad
python3 ~/.claude/skills/freecad/scripts/install.py --json

# no FreeCAD yet? add --install-freecad: fetches the current official AppImage
# (SHA256-verified, no root). Do not `apt install freecad` blind — Ubuntu 22.04
# still ships 0.19.2, and this skill needs 1.0+.
```

That finds FreeCAD, installs the upstream MCP stack from a pinned commit
(straight from GitHub — no npm), makes `mcp` importable, applies the patches,
registers the MCP server with Claude Code, and then **builds a cylinder headless
and checks its volume**, so exit `0` means the toolchain genuinely works. Use
`--check` to look without changing anything, `--headless-only` to skip the MCP
half entirely.

Doing it by hand, per-platform notes, and troubleshooting: **[INSTALL.md](INSTALL.md)**.

> `~/.claude/skills/<name>` makes it a **personal** skill, available in every
> project. Use `<repo>/.claude/skills/<name>` to scope it to one project.

> **The patches are not optional.** Upstream mutates the document from a socket
> worker thread, which kills FreeCAD the first time Claude creates one. Re-run
> `apply_patches.py` after any upstream update — it is idempotent and reversible.

## Usage

Just describe what you want. The skill triggers whenever you mention FreeCAD, a
`.FCStd` file, or local CAD work. You can also invoke it explicitly:

```
/freecad a 40mm flange with 6x M5 holes on a 60mm bolt circle, export STEP
```

Things to ask for:

- "Model a 10 mm ring with a 6 mm bore and show it in my FreeCAD window."
- "Open `bracket.FCStd`, make the plate 3 mm thicker, and re-export the STL."
- "Generate ring variants from 20 to 40 mm and export each as STEP." (headless)
- "How much does this part weigh in aluminium?"

Claude reads the current document before changing it, builds in one call, then
verifies the volume against the analytic value and reports the numbers.

### Using the library directly

`fcbuild` is a normal module — usable from the FreeCAD Python console, a macro,
or a headless script, with no Claude involved. Everything is **millimeters**.

```python
import sys, os
sys.path.insert(0, os.path.expanduser("~/.claude/skills/freecad/scripts"))
import fcbuild as fcb

d     = fcb.doc("Flange")
plate = fcb.cylinder(diameter=80, height=8, name="Plate")
plate = fcb.holes(plate, fcb.bolt_circle(6, 30), diameter=5.5)  # one boolean
plate = fcb.hole(plate, 0, 0, diameter=25)                      # centre bore
fcb.export_step(plate, "flange.step")
print(fcb.report())
```

Run it headless:

```bash
python3 ~/.claude/skills/freecad/scripts/fcsession.py headless flange.py
```

## Repository structure

```
freecad/
├── SKILL.md                      # the skill: operating procedure, model, workflows
├── README.md                     # this file
├── INSTALL.md                    # requirements and setup, both paths
├── AGENTS.md                     # unattended install, for an agent given this URL
├── scripts/
│   ├── fcbuild.py                # geometry library that runs INSIDE FreeCAD
│   ├── fcsession.py              # outside FreeCAD: status/launch/restart/headless
│   ├── install.py                # one-command unattended setup; --check / --json
│   └── apply_patches.py          # applies the patches below; --check / --revert
├── patches/
│   ├── README.md                 # what each fix does, and why it is needed
│   ├── socket_server.patch       # addon: main-thread dispatch, instant wake, names
│   └── working_bridge.patch      # bridge: full-reply reads, live FreeCAD probe
└── references/
    ├── mcp-tools.md              # the MCP surface, reply shapes, what to avoid
    ├── lessons-learned.md        # verified fixes for crashes and silent failures
    └── efficiency.md             # one-call builds, UI blocking, headless
```

## Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| Only `check_freecad_connection` and `test_echo` offered | The MCP bridge cached a startup probe from before FreeCAD was running. Reconnect the MCP server (`/mcp`). |
| FreeCAD dies mid-call, Qt "different thread" warnings | The AI Copilot addon is running pre-patch code — document work must be marshalled onto the main thread. See `references/lessons-learned.md` #1. |
| Call returns `"success": true` but nothing happened | A failed `execute_python` reports the error *in the result string*. Look for `Python execution error:`. Lesson #2. |
| Request hangs until timeout | Reading the socket to EOF; the server keeps the connection open. Read until the JSON parses. Lesson #3. |
| Edits to `fcbuild.py` have no effect | FreeCAD caches modules. `importlib.reload(fcb)` — and `fcsession.py restart` after changing the addon. |
| A dimension check fails by ~0.01 mm | `BoundBox` is tessellation-derived on curved solids. Verify with `Shape.Volume`. Lesson #8. |

## Notes

- **Documents are not auto-saved.** A model built in your live session is lost on
  a crash unless saved.
- The live session is *yours* — the skill reads the object tree before changing
  anything and confirms before deleting or overwriting.
- Heavy or repetitive work belongs in headless mode, where it cannot freeze your
  window.

## License

Provided as-is for use with Claude Code.
