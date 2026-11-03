# Driving FreeCAD efficiently — fewer calls, responsive UI

There is no network and no rate limit here, so the costs are different from a
cloud CAD API. Two things actually bite: **every call freezes the user's
window**, and **every call costs you context**.

## The constraint: calls run on the GUI main thread

Since the 2026-07-26 thread-safety patch, every MCP tool call is dispatched onto
FreeCAD's main thread — the only correct place for document work
(lessons-learned #1). While a call executes, the window does not repaint. The
dispatcher gives up after 60 s.

That freeze is a consequence of running the work as one uninterrupted callback,
not a rule of Qt. Pumping the event loop mid-operation would avoid it but makes
the operation re-entrant — a stray click or a second call could mutate the
document halfway through a boolean. The principled alternative is to compute
off-thread and only touch the document on the main thread: OCC shape math
(`Part.makeCylinder`, `shape.cut`) involves no document and no Qt; only
`addObject`, property assignment and `recompute` truly need main-thread
affinity. Worth doing only if a build ever runs long enough to be felt.

Measured round trips on a live session (FreeCAD 1.1.3, trivial geometry):

| Call | Time |
|---|---|
| `execute_python` (small) | a few ms |
| `create_document` | ~0.12 s |
| `part_operations` cylinder | ~0.30–0.55 s |
| `cut` | ~0.12 s |
| `set_view` / `fit_all` | ~0.08 / ~0.31 s |
| `screenshot` 640×480 | ~0.11 s, ~13.5 KB of base64 |

Individually cheap. The problem is multiplicity.

Those figures postdate a second fix. The addon used to poll its task queue on a
100 ms timer, so **every** call — even `result = 1+1` — waited for the next tick:
measured 100.26 ms median, pinned, regardless of the work. Replacing the poll
with a queued-signal wakeup (lessons-learned #14) dropped the dispatch floor to
~0.2 ms. If you measure a flat ~100 ms on trivial calls, FreeCAD is running
pre-fix addon code and needs a restart.

## The win: one call per build

A twenty-step model built as twenty calls is twenty UI freezes and twenty
results to read back. The same model in one `execute_python` is one of each. A
full test build — a tube, a plate with six drilled holes, a filleted rim, a
PartDesign body with a sketch and pad, an STL and a STEP export, a view change
and a verification report — runs comfortably inside a single call.

So: assemble the whole script, send it once, and return one structured summary.

```python
# preamble ... then the entire build ... then:
result = fcb.report()          # one JSON blob: volumes, bbox, solids, validity
```

Reach for a second call when you genuinely need to *see* an intermediate result
before deciding what to do next — reading an unfamiliar document's tree, or
inspecting `fcb.edge_table()` before choosing edges to fillet. That is real
feedback, not chatter.

## Do not stream images through the response

`view_control screenshot` base64-encodes the PNG into the reply — ~13.5 KB of
context for an 800×600 view, and it grows with resolution. Prefer
`fcb.shot("/path/x.png")`, which writes a file. Then only read that file if you
actually need to look at it; often `fcb.look()` (just framing the model in the
user's viewport) is all that was wanted.

## Verify with arithmetic, not with more calls

Every dimension you generated is a number you already know, so the expected
volume is a formula — `π(ro²−ri²)h` for a tube, `lwh − nπr²t` for a drilled
plate. `fcb.expect_volume(obj, expected)` compares in-process, costing nothing.
Reserve a real inspection call for the things arithmetic cannot predict: solid
*count* after a boolean that might have merged or lost a body, and validity.

Verify **before** dress-up features, or account for them: a fillet removes
material, so a post-fillet volume will sit slightly under the analytic figure
(a 0.8 mm fillet on six holes came in 0.08% low — correct, not a bug).

## Send heavy work to headless

`fcsession.py headless script.py` runs `freecadcmd` in a separate process with
no GUI: no freezing, no display needed, and the user's session is untouched. It
is the right home for variant sweeps, bulk conversion, long recomputes, and CI.
`fcbuild` runs there unchanged — GUI calls degrade to no-ops — so the same
script works in both places.

Its stdout is noisy with progress percentages, so print marked lines (or one
final JSON blob) and grep for them.

## Rebuild rather than patch

Regenerating a document from a script is usually cheaper and far more legible
than surgically editing an existing tree — and it keeps the script as the single
source of truth for the part. `fcb.clear(doc)` then rebuild. Reserve in-place
edits for the user's own hand-built documents, which you should not be
regenerating anyway.
