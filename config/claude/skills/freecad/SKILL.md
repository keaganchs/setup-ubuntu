---
name: freecad
description: Create, modify, inspect, and export CAD models in FreeCAD — parts, sketches, booleans, patterns, assemblies, STL/STEP — driven through the local FreeCAD MCP tools or headless freecadcmd. Fully offline: no account, no API keys, no network. Invoke explicitly as /freecad <task>, or use it automatically whenever the user mentions FreeCAD, a .FCStd file, an open FreeCAD window, or wants local/offline CAD work — modelling a part, editing geometry, drilling holes, generating design variants, or exporting for 3D printing or machining — even if "FreeCAD" is not named. Prefer this over cloud CAD skills whenever the work is local or FreeCAD is already open.
argument-hint: [what to model, modify, or export — e.g. "a 40mm flange, 6x M5 on a 60mm bolt circle, export STEP"]
---

# FreeCAD Automation

Drive FreeCAD programmatically: build solids and parametric features, edit open
documents, measure and verify geometry, and export for printing or machining.
Everything runs on this machine.

## Operating procedure (when invoked as /freecad <task>)

The task is in `$ARGUMENTS`. If that is empty, use the request from the
conversation instead.

1. **Understand the project context first.** Before touching FreeCAD, read what
   the project already knows: the auto-loaded `CLAUDE.md`, and scan for a `cad/`,
   `freecad/`, or `hardware/` directory, existing `.FCStd` files, build scripts,
   or parameter files. Match the project's conventions — units, naming, where
   outputs go — instead of inventing your own.
2. **Check the session.** Confirm FreeCAD is up and answering:
   `python3 ~/.claude/skills/freecad/scripts/fcsession.py status`. If it is down,
   `fcsession.py launch`. If the task is pure batch work with no need for the
   user to watch, prefer headless (see below) and leave their session alone.
   If the socket never comes up, or FreeCAD dies mid-call, the stack itself is
   the problem: `scripts/install.py --check --json` reports which piece is
   missing or unpatched, and re-running it without `--check` repairs it.
3. **Resolve the target.** New part → a new document. Existing work → open the
   `.FCStd` or use the active document, and **read the current object tree before
   changing anything** (`fcb.report()` or the `list_objects` operation). The open
   document is the user's live work; treat it as such.
4. **Plan, then state it.** Say briefly what you will build and what will change.
   For anything that deletes objects or overwrites a file, confirm first.
5. **Execute** — normally one `mcp__freecad__execute_python` call, using the
   strategy section below.
6. **Verify and report.** Check volume against the number you expect, then show
   the user the result — `fcb.look()` to frame it in their viewport, or
   `fcb.shot(path)` for an image. Report the numbers, not just "done".

## The model (read this once)

- A **document** (`.FCStd`) holds **objects**. There is no cloud, no workspace,
  no versioning layer — just a file and the objects in it. Several documents can
  be open at once; one is active.
- Every solid object has a `.Shape` (the OCC B-rep) carrying `Volume`, `Area`,
  `BoundBox`, `Solids`, `Faces`, `Edges`. This is your ground truth for
  verification.
- Two ways to build, and the choice matters to the user:
  - **Part** (CSG): primitives combined with boolean cut/fuse/common. Fast,
    robust, easy to generate. The result is a boolean tree.
  - **PartDesign**: a `Body` containing a `Sketch` driving `Pad`/`Pocket`
    features. Slower to construct, but the user can open the sketch and change a
    dimension. Prefer it when they will keep editing the part by hand.
- Booleans **consume their operands**: after a cut, `Base` and `Tool` become
  hidden children of the result. Refer to the returned object afterwards, not
  the originals.
- Units are **millimeters and degrees** natively — no conversion layer.

## How to drive it

**Default: one `execute_python` call using the bundled `fcbuild` module.**
FreeCAD's Python API is its real, documented interface; the typed MCP
dispatchers are a thin wrapper over a fraction of it. `fcbuild` ships with this
skill and is imported *by* FreeCAD, so a whole build travels as one short call:

```python
import sys, os, importlib
p = os.path.expanduser("~/.claude/skills/freecad/scripts")
if p not in sys.path: sys.path.insert(0, p)
import fcbuild as fcb; importlib.reload(fcb)
```

Put that preamble at the top of every `execute_python` call. `importlib.reload`
matters: FreeCAD caches modules for the life of the process, so without it your
edits to `fcbuild.py` stay invisible until FreeCAD restarts.

Return values are stringified, so end with `result = fcb.report()` (or
`json.dumps(...)`) to get structured output back.

**Batch the whole build into that one call.** Every call runs on FreeCAD's main
GUI thread and freezes the window while it executes, and each round trip costs
you a result to read. Twenty small calls is twenty freezes and twenty
paste-backs; one call is one. See `references/efficiency.md`.

**Typed dispatchers** — `mcp__freecad__part_operations`,
`partdesign_operations`, `view_control` — are fine for a genuine one-liner
("show me the isometric view", "make a 10mm cube"). They cover a fraction of
FreeCAD and have no export operation, so reach for `execute_python` as soon as a
task has more than one step.

**Headless** — `fcsession.py headless <script.py>` runs `freecadcmd` with no GUI
at all. Use it for batch work: variant sweeps, converting a directory, anything
in CI. It does not disturb the user's open session and needs no display.
`fcbuild` works unchanged there — its GUI calls become no-ops.

## Common workflows

**Build a part and verify it**
```python
d = fcb.doc("Flange")
plate = fcb.cylinder(diameter=80, height=8, name="Plate")
plate = fcb.holes(plate, fcb.bolt_circle(6, 30), diameter=5.5)   # 6 holes, ONE cut
plate = fcb.hole(plate, 0, 0, diameter=25)                       # centre bore
fcb.look("isometric")
result = fcb.report()          # volumes, bbox, solid count, validity
```
**Check the geometry is actually right**
```python
import math
expected = math.pi*40**2*8 - 6*math.pi*2.75**2*8 - math.pi*12.5**2*8
result = str(fcb.expect_volume(plate, expected))   # {'ok': True, ...}
```
**Parametric part the user can keep editing**
```python
b  = fcb.body("Bracket")
sk = fcb.sketch_polygon([(0,0),(60,0),(60,25),(0,25)], body_obj=b)
pad = fcb.pad(sk, 8, body_obj=b)      # sketch stays editable in the GUI
```
**Round the edges you mean, not all of them**
```python
rim = fcb.circular_edges(plate, radius=2.75, z=plate.Shape.BoundBox.ZMax)
plate = fcb.fillet(plate, rim, 0.8)   # fcb.edge_table(plate) lists candidates
```
**Export**
```python
fcb.export_step(plate, "/path/flange.step")   # exact B-rep, for CAD/machining
fcb.export_stl(plate, "/path/flange.stl")     # mesh, for 3D printing
fcb.save("/path/flange.FCStd")
```
**Variant sweep, headless** (`fcsession.py headless sweep.py`)
```python
for dia in (20, 30, 40):
    d = fcb.doc("V%d" % dia); fcb.clear(d)
    fcb.export_step(fcb.tube(dia, dia-8, 5), "/out/ring_%d.step" % dia)
```

## Guardrails

- **The open document is the user's work.** Read the tree before you change it,
  and confirm before deleting objects or overwriting a `.FCStd`.
- **Documents are not auto-saved.** If the user wants to keep what you built,
  save it or tell them to. A crash loses an unsaved document entirely.
- **Verify with volume, not the bounding box.** `BoundBox` on curved solids comes
  from the tessellation and reads slightly under nominal — a Ø10 cylinder
  measures ~9.992. Volume is exact.
- **A green tree is not proof.** A boolean can silently swallow a body and a bad
  profile can pad to nothing. Compare against a number you computed.
- **Cutting tools need overshoot.** A cutter whose face is exactly coplanar with
  the target's face can leave a zero-thickness sliver. `fcb.hole`/`fcb.tube`
  handle this; do the same when rolling your own.
- **Editing `fcbuild.py` or the addon needs a reload.** `importlib.reload` covers
  `fcbuild`; changes to the AI Copilot addon itself need
  `fcsession.py restart`.

## Maintaining this skill

`references/lessons-learned.md` is this skill's persistent memory. **Whenever you
hit and resolve a real problem — a crash, a silently wrong solid, an API that
does not behave as documented, a bad assumption about the data model — record it
there so no future session repeats it.** Treat a debugging session that produced
a fix but no logged lesson as unfinished.

How to log it: append a numbered entry in the existing **symptom → cause → fix**
format, with the exact error text, the call that triggered it, and the precise
correction. If the fix belongs in code, patch `scripts/fcbuild.py` too and
reference it from the lesson. If a lesson becomes wrong, correct it rather than
leaving stale guidance.

The same applies to capability: if you find yourself writing the same helper
inline twice, it belongs in `fcbuild.py`.
