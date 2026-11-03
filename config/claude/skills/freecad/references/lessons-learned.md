# FreeCAD automation — lessons learned (field notes)

Hard-won, verified-in-practice notes. Each entry is **symptom → cause → fix**.

First logged: 2026-07-26, while patching the FreeCAD MCP stack
(contextform/freecad-mcp + the AI Copilot workbench) and building parts through
it. Entries 1–6 and 14 are defects found and fixed in that stack; 7–13 are
modelling and tooling traps hit while driving it.

---

## 1. Document mutation MUST happen on FreeCAD's main thread — or the process dies
- **Symptom:** a wall of Qt warnings — `QObject: Cannot create children for a
  parent that is in a different thread`, `QBasicTimer::start: QBasicTimer can
  only be used with threads started with QThread` — then
  `AppRun: line 34: <pid> Killed`. FreeCAD vanishes mid-call.
- **Cause:** the AI Copilot addon handled `execute_python` and `part_operations`
  on the per-connection socket **worker thread**. Creating a document or an
  object builds Qt view providers, which must have main-thread affinity.
- **Fix:** every tool now dispatches through `run_in_gui_thread()` in
  `~/.local/share/FreeCAD/v1-1/Mod/AICopilot/socket_server.py` (patched
  2026-07-26; `.bak-prethread` holds the original). The helper short-circuits
  when already on the main thread, so handlers can nest without deadlocking.
- **Watch out:** reinstalling or updating the addon reverts this and the crash
  comes straight back. Check that `socket_server.py` still defines
  `run_in_gui_thread` before blaming your own code.

## 2. `execute_python` reports failure with `"success": true`
- **Symptom:** the call looks fine —
  `{"success": true, "result": "Python execution error: 'NoneType' object has no attribute 'Shape'"}`
  — and a build silently continues on wrong assumptions.
- **Cause:** the handler catches exceptions and **returns the message as an
  ordinary result string**. The envelope's `success` flag only reports that the
  socket round trip worked, not that your code did.
- **Fix:** treat a result beginning `Python execution error:` (or `Error `) as a
  failure. Never infer success from the envelope alone.

## 3. Reading the socket: stop at the first complete JSON reply
- **Symptom:** a request that "works" but takes exactly the socket timeout to
  return, or returns nothing at all.
- **Cause:** the server keeps the connection **open** after replying, so reading
  to EOF blocks until timeout. Reading a single fixed-size chunk has the
  opposite failure (see #4).
- **Fix:** accumulate chunks and stop as soon as the buffer parses as JSON —
  what `fcsession.call()` does.

## 4. `recv(8192)` truncated every screenshot
- **Symptom:** `view_control` screenshot replies were unparseable JSON with
  sliced base64.
- **Cause:** the MCP bridge read the reply with one `recv(8192)`. A modest
  800×600 PNG is ~13.5 KB encoded.
- **Fix:** patched `~/.freecad-mcp/working_bridge.py` to read until the JSON
  completes. Prefer `fcb.shot(path)` anyway — writing a file beats base64-ing an
  image through the response.

## 5. MCP tools vanish if FreeCAD starts after the bridge
- **Symptom:** only `check_freecad_connection` and `test_echo` are offered, and
  the connection check insists FreeCAD is not running when it plainly is.
- **Cause:** the bridge probed for the socket **once at startup** and cached it,
  gating tool registration on that stale value.
- **Fix:** patched to probe live per call and always advertise the tools. If you
  see the short tool list, the bridge is running pre-patch code — reconnect the
  MCP server.

## 6. Primitive creators ignored the `name` argument
- **Symptom:** `part_operations cylinder name=OuterCyl` created `Cylinder`, and
  the follow-up boolean failed with `Base object not found: OuterCyl`.
- **Cause:** the handlers hardcoded `addObject("Part::Cylinder", "Cylinder")`
  while the MCP schema advertised `name`.
- **Fix:** patched all six primitive creators to honour it. The reply always
  states the real object name — read it rather than assuming.

## 7. `pkill -f freecad` kills the shell running it
- **Symptom:** a restart one-liner dies partway with a strange exit code, having
  killed FreeCAD but never relaunched it.
- **Cause:** `pkill -f` matches against full command lines — **including its
  own**, since the pattern appears in the shell's command string.
- **Fix:** bracket a character so the pattern cannot match itself:
  `pkill -f 'usr/bin/freeca[d]'`. `fcsession.restart()` does this.

## 8. `BoundBox` is tessellation-derived — do not assert on it
- **Symptom:** a Ø10 mm cylinder reports a bounding box of 9.9924 × 9.9962 mm; a
  dimension check "fails" on correct geometry.
- **Cause:** `Shape.BoundBox` is computed from the tessellated representation,
  so curved solids read slightly under nominal.
- **Fix:** verify with `Shape.Volume` against an analytic value (exact to 4+
  significant figures in practice). Use BoundBox only for placement/extent
  sanity checks, with tolerance.

## 9. Drill a hole pattern with ONE boolean, not one per hole
- **Symptom:** an object labelled `Plate_drilled_drilled_drilled_drilled`, a
  deeply nested tree, and slow recomputes.
- **Cause:** calling a single-hole cut in a loop nests a new `Part::Cut` per
  hole, each with its own recompute.
- **Fix:** fuse all cutting tools and cut once — `fcb.holes(target, positions,
  diameter)`. It also keeps the label stable instead of accreting suffixes.

## 10. Cutting tools need overshoot past both faces
- **Symptom:** a "through" hole that does not fully break through, or a face
  that renders with a zero-thickness artefact.
- **Cause:** a cutting solid whose end face is exactly **coplanar** with the
  target's face is a degenerate case for the boolean kernel.
- **Fix:** extend the tool ~1 mm past both faces. `fcb.hole`/`fcb.tube` size the
  tool from the target's bounding box and do this automatically.

## 11. Fillet and chamfer take 1-based edge INDICES — select them by geometry
- **Symptom:** a fillet lands on the wrong edges after any change to the model.
- **Cause:** `Part::Fillet.Edges` wants `(index, r1, r2)` tuples with **1-based**
  indices into `Shape.Edges`. Hardcoded indices are invalidated by every edit.
- **Fix:** select by geometry — `fcb.circular_edges(obj, radius=..., z=...)`,
  and prefer relative references (`z=obj.Shape.BoundBox.ZMax` = "the top rim")
  so the selection survives a dimension change. `fcb.edge_table(obj)` lists what
  is available when you do not yet know.

## 12. The socket file outliving the process
- **Symptom:** `os.path.exists("/tmp/freecad_mcp.sock")` is true, every request
  hangs.
- **Cause:** a crashed FreeCAD leaves the socket file behind. Existence proves
  nothing about a listener.
- **Fix:** test by **connecting**, not by stat-ing — `fcsession.is_running()`.
  The addon unlinks a stale socket on startup, so a restart clears it.

## 13. Headless stdout is polluted by progress output
- **Symptom:** the results printed by a `freecadcmd` script are buried under
  hundreds of lines of `(87 %)`, and tailing the output shows only percentages.
- **Cause:** mesh export and recompute write progress to stdout in console mode.
- **Fix:** print your own marked lines and grep for them, or emit one JSON blob
  at the end and parse the last line.

## 14. A 100 ms polling timer was the entire cost of a small call
- **Symptom:** every call takes ~100 ms no matter how trivial. Timing 15 runs of
  `result = 1+1` gave `min 3.0 / median 100.1 / max 100.5 ms` — pinned to the
  ceiling, with one outlier that happened to land just before a tick.
- **Cause:** the addon drained its task queue from
  `QTimer.singleShot(100, process_gui_tasks)`, a 10 Hz poll. Work queued just
  after a tick waits a full interval. The dispatch delay, not the geometry, was
  dominating every small call.
- **Fix:** wake the main thread on demand with a queued signal — a `QObject`
  constructed on the main thread whose `Signal` is connected with
  `Qt.QueuedConnection`; emitting from a worker is thread-safe and Qt delivers
  the slot on the next event-loop pass. Measured in FreeCAD's own Qt: 100.26 ms
  median polling → 0.08 ms signalled; end-to-end through `run_in_gui_thread`,
  0.18 ms median. The timer stays as a fallback.
- **Do not** reach for `QTimer.singleShot(0, ...)` from the worker thread
  instead. Timers belong to the thread that starts them, and doing this is what
  produces `QBasicTimer::start: QBasicTimer can only be used with threads
  started with QThread` — the same family of warning as the #1 crash.

## 15. `if __name__ == "__main__":` NEVER fires in a headless script
- **Symptom:** `fcsession.py headless build.py` runs, prints the FreeCAD banner,
  exits 0 — and produces **no output and no file**. The same build code works
  when imported and called by hand, so the geometry is provably fine.
- **Cause:** `freecadcmd script.py` execs the file as a **module named after the
  file** — `build_brake.py` runs with `__name__ == "build_brake"`, never
  `"__main__"`. A `__main__` guard therefore silently excludes the entry point
  and the script is a no-op that still exits 0.
- **Do not** "fix" this with `if __name__ != "build_brake":`. That is the same
  string `import build_brake` produces, so `__name__` **cannot** distinguish
  "freecadcmd ran this file" from "something imported it" — the guard then fires
  on import and never on the actual run. (Misleading clue: in `-c` mode
  `run_headless` writes a temp file, so `__name__` shows up as
  `fc_headless_ftqzzu15` — a filename, not a generated marker. Do not
  generalise from it.)
- **Fix:** compare against the script the interpreter was handed —
  `sys.argv` is `['.../freecadcmd', '/abs/path/build_brake.py']` and `__file__`
  is set:
  ```python
  _ran = len(sys.argv) > 1 and os.path.realpath(sys.argv[-1]) == os.path.realpath(__file__)
  if __name__ == "__main__" or _ran:      # fires for freecadcmd AND python3
  ```
  Verify both directions — run it as a script and check the artefacts appear,
  then import it and check it stays quiet. Never trust a headless run that
  printed nothing: emit one marked line unconditionally so silence is
  unambiguous.

## 16. Objects built headless open INVISIBLE in the GUI
- **Symptom:** a headless build saves a perfect `.FCStd` — correct volumes,
  valid solids, right bounding boxes — but opening it in the GUI and
  screenshotting yields an empty dark frame. `ViewFit` does not help, and the
  tree looks normal.
- **Cause:** `freecadcmd` has no view providers (`obj.ViewObject is None`), so
  nothing ever writes the GuiDocument visibility state. On opening in the GUI
  every object materialises with `Visibility = False` — groups included.
- **Fix:** set it explicitly after opening, before framing or shooting:
  `for o in doc.Objects: o.ViewObject.Visibility = True`, then `doc.save()` so
  it sticks. `ShapeColor` has the same root cause — it cannot be assigned
  headless at all, so apply colours in the GUI pass and re-save. Guard any
  colour/visibility line in a dual-mode script with
  `if getattr(o, "ViewObject", None) is not None`.

## 17. `Shape.BoundBox` is the control hull on anything `transformGeometry` touched
- **Symptom:** a site model built to a hard 210 x 210 mm plate reported
  `bbox 210.0 x 214.9` and `YMin = -4.4`. Clipping the offending solids with
  `common()` against the plate changed nothing — the number stayed put. The
  exported STL measured exactly `0.00..210.00` in both axes.
- **Cause:** `Part.makeSphere(1)` scaled by `App.Matrix().scale(rx,ry,h)` and
  passed through `transformGeometry` becomes a **B-spline** surface. OCC's
  `BndLib` bounds a NURBS by its **control polygon**, which for a scaled sphere
  bulges well outside the real surface. A half-dome of height 10 reported
  `ZMin` about `-h` — the trimmed-away half.
- **Fix:** never size- or fit-check curved solids with `BoundBox`. Measure the
  tessellation instead — read the binary STL's vertices, or
  `MeshPart.meshFromShape(...).BoundBox`. Keep `BoundBox` for cheap *conservative*
  culling (it never under-reports), which is exactly what a clip pre-filter wants.
- **Related:** the same inflation makes `expect_volume`-style bbox sanity checks
  useless on lofted/scaled shapes. `Volume` stays exact; trust that.

## 18. `MeshPart.meshFromShape` on a Compound emits unwelded facets
- **Symptom:** one STL exported from a `Part::Feature` whose Shape was a
  `Part.Compound` of 552 valid solids. `Mesh.isSolid()` was `False`,
  `countComponents()` returned **10409** for 552 bodies, and
  `hasSelfIntersections()` was `True` — the file looked unprintable.
- **Cause:** meshing a compound tessellates each face independently and does not
  sew shared vertices, so every face lands as its own disconnected shell.
  Per-solid meshing does sew, because OCC carries the shared-edge topology
  inside a single solid.
- **Fix:** mesh solid by solid and weld each, then concatenate:
  ```python
  big = Mesh.Mesh()
  for sol in shape.Solids:
      m = Mesh.Mesh(MeshPart.meshFromShape(Shape=sol, LinearDeflection=0.06,
                                           AngularDeflection=0.35,
                                           Relative=False).Topology)
      m.removeDuplicatedPoints(); m.harmonizeNormals()
      assert m.isSolid()          # per-solid, this now holds
      big.addMesh(m)
  ```
  `countComponents()` then equals the solid count and every shell is closed —
  which slicers union correctly. Note `.Topology`, not `.Facets`: `Facets`
  hands back independent triangles and re-introduces the same problem.
- **When you need one watertight body:** `sols[0].multiFuse(sols[1:])` followed
  by `removeSplitter()` handled 550 solids in ~40 s and returned a single valid
  solid. Check `len(fused.Solids) == 1`; more than one means something floats —
  a real defect worth chasing, not a meshing artefact.

## 19. Long `isInside` probes freeze the GUI thread; run them headless, per-solid

- **Symptom:** `execute_python` returns "GUI task did not complete within 60.0s
  - FreeCAD's main thread may be busy", and the session stays wedged — later
  calls also time out until `fcsession.py restart`.
- **Cause:** a grid of `Shape.isInside()` samples over a *fused* solid
  (hundreds of faces) ran on the GUI main thread. On the fused body each query
  is ~100× slower than on the original small solids.
- **Fix:** run point-probes with `freecadcmd` on the unfused compounds
  (`Model`/`Roof`), pre-filtering candidates by `BoundBox` before calling
  `isInside`, and bisecting along Z instead of linear scans. A 26×18 top-surface
  grid that never finished on the fused solid completes in seconds this way.

## 20. GUI region screenshots: fit quirks that produce blank or sliced frames

Hard-won recipe for zoomed screenshots of one area of a large model:

- `setViewDirection()` can silently stop applying mid-session (frames keep the
  previous orientation). The axis presets `viewLeft/viewRight/viewTop/...`
  always apply. Prefer them, and pick the preset facing the target.
- `Gui.SendMsgToActiveView("ViewSelection")` on a hidden helper box is the
  reliable zoom, BUT the near clip plane lands ~at the box centre along the
  view axis: anything in the camera-side half of the box is sliced away.
  Offset the helper box **toward the camera** by ~0.55·size so the target sits
  just beyond the near plane. Side effect: occluders in front get clipped off,
  which is often what you want.
- Do not hand-edit the camera via `setCamera()` position/near/far — the
  auto-clip planes are not recomputed for a teleported camera and you get an
  all-white frame.
- Orthographic axis views superpose everything in the view direction: check
  what else shares the target's row/column before blaming the camera (a
  monument 120 m behind the target can sit dead centre in frame).
- Navigation animation can let `saveImage` catch the camera mid-flight; turn
  it off first:
  `App.ParamGet("User parameter:BaseApp/Preferences/View").SetBool("UseNavigationAnimation", False)`.

## 21. `AnimationDuration = 0` poisons every snap rotation with NaN — and it persists

- **Symptom:** clicking the navigation cube (or calling `viewFront()` etc.)
  flings the view off screen; `getCamera()` shows `position -nan -nan -nan`.
  Survives `ViewFit` (which repairs the camera, until the next snap) and even
  a full FreeCAD restart.
- **Cause:** setting `App.ParamGet("User parameter:BaseApp/Preferences/View")
  .SetInt("AnimationDuration", 0)` (e.g. to make scripted screenshots
  deterministic). ParamGet writes go to user.cfg, so the 0 persists across
  processes; every animated view snap then runs a zero-length animation and
  the interpolation divides by zero → NaN camera. `UseNavigationAnimation`
  False does NOT protect the snap path.
- **Fix:** `SetInt("AnimationDuration", 500)` (the default), then one
  `ViewFit` to heal the current NaN camera. For deterministic scripted
  screenshots prefer `SetBool("UseNavigationAnimation", False)` alone plus a
  short `time.sleep` + `Gui.updateGui()` — never AnimationDuration 0 — and
  restore the flag afterwards.

## 22. View presets animate — `saveImage` right after `viewLeft()` captures mid-flight
**Symptom:** with `AnimationDuration=500` (the safe value per lesson 21),
calling `view.viewLeft(); view.fitAll(); view.saveImage(...)` in one
`execute_python` produced a tilted half-rotated render, not the orthographic
elevation.
**Cause:** the axis presets start a 500 ms animated camera transition;
`saveImage` fires synchronously while the camera is still travelling.
**Fix:** pump the event loop until the animation lands before shooting:
```python
from PySide6 import QtWidgets   # FreeCAD 1.1.3 ships PySide6, not PySide2
import time
def settle(sec=0.9):
    t0 = time.time()
    while time.time() - t0 < sec:
        QtWidgets.QApplication.processEvents(); time.sleep(0.02)
v.viewLeft(); settle(); v.fitAll(); settle(); v.saveImage(...)
```
Do NOT "fix" it by setting AnimationDuration=0 — that reintroduces the NaN
camera poison of lesson 21.

## 23. One `multiFuse` over hundreds of solids is quadratic — batch it
**Symptom:** a whole-model union of ~350 solids that had taken ~70 s ran for
13 minutes without finishing (193 % CPU, 4.4 GB RSS, not hung) after the model
gained 158 blind recesses cut into two large wall solids. Had to be killed
twice.
**Cause:** `shape.multiFuse(rest)` builds one intersection graph over every
argument at once. Cost scales with the *total* face count, and a boolean cut
leaves thousands of split coplanar faces behind — so each recess inflates
every later operation.
**Fix:** two things, both cheap.
1. Refine right after cutting, while the solid is still on its own:
```python
try:    s = s.cut(cutter).removeSplitter()
except Exception: pass          # keep the un-refined solid rather than none
```
2. Union in batches instead of all at once — union is associative, so the
   result is the same shape:
```python
def batch_fuse(sols, k=16):
    cur = [s for s in sols if s is not None and s.Volume > 1e-9]
    while len(cur) > 1:
        nxt = []
        for i in range(0, len(cur), k):
            grp = cur[i:i+k]
            if len(grp) == 1:
                nxt.append(grp[0]); continue
            f = grp[0].multiFuse(grp[1:])
            try:    f = f.removeSplitter()
            except Exception: pass
            nxt.append(f)
        cur = nxt
    return cur[0]
```
Reach for this whenever a fuse's argument count is in the hundreds, and
especially when the operands carry blind pockets rather than through-cuts.

## 24. `view.getCameraNode()` needs pivy imported first
**Symptom:** `Gui.activeDocument().activeView().getCameraNode()` raised
`RuntimeError: No SWIG wrapped library loaded`, and because it was mid-script
it aborted everything after it — including the colour and visibility pass that
had not run yet. `viewIsometric()`, `fitAll()` and `saveImage()` all worked
fine in the same view object, so the view was not the problem.
**Cause:** `getCameraNode()` returns a Coin3D node, and the SWIG bindings for
it are only loaded once pivy has been imported in that interpreter session.
A fresh `freecadcmd`/GUI session that has not touched pivy has no wrapper.
**Fix:** import it first, in the same call:
```python
from pivy import coin                      # loads the SWIG wrappers
cam = Gui.activeDocument().activeView().getCameraNode()
cam.height.setValue(cam.height.getValue() * 0.42)   # fitAll leaves it loose
```
Two habits this argues for: put camera work in its OWN `execute_python` call
so a failure there cannot take the document setup with it, and wrap each
step in `try/except` that appends to a log you return, rather than letting one
exception abort the batch.
