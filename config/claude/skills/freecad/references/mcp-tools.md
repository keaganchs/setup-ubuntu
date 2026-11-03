# The FreeCAD MCP surface — what exists, what to trust

The MCP server (`~/.freecad-mcp/working_bridge.py`) forwards to a socket server
inside FreeCAD (the AI Copilot workbench,
`~/.local/share/FreeCAD/v1-1/Mod/AICopilot/socket_server.py`). Both were patched
2026-07-26; see `lessons-learned.md` #1–#6.

## Table of contents
1. The five MCP tools
2. Reliability map — what to use, what to avoid
3. Reply shapes and how they lie
4. Talking to the socket without MCP
5. The full underlying tool list

---

## 1. The five MCP tools

| Tool | Purpose |
|---|---|
| `mcp__freecad__execute_python` | Run FreeCAD Python. **The one that matters.** |
| `mcp__freecad__part_operations` | Primitives, booleans, transforms (Part workbench) |
| `mcp__freecad__partdesign_operations` | Parametric features (Body/Sketch based) |
| `mcp__freecad__view_control` | View, screenshot, document and object management |
| `mcp__freecad__continue_selection` | Resume an operation that asked the user to pick geometry |

**`part_operations`** — `operation` is one of `box, cylinder, sphere, cone,
torus, wedge, fuse, cut, common, section, move, rotate, scale, mirror, loft,
sweep, extrude, revolve`, plus dimension args (`radius`, `height`, `length`,
`width`, `radius1/2`, `x/y/z`, `angle`), `name`, and for booleans `base` +
`tools[]` or `objects[]`.

**`view_control`** — `operation` is one of `screenshot, set_view, fit_all,
zoom_in, zoom_out, create_document, save_document, list_objects, select_object,
clear_selection, get_selection, hide_object, show_object, delete_object, undo,
redo, activate_workbench`.

**`partdesign_operations`** — `pad, revolution, loft, sweep, additive_pipe,
groove, subtractive_sweep, fillet, chamfer, mirror, hole, counterbore,
countersink`. Read §2 before using these.

## 2. Reliability map

**Use `execute_python` for anything with more than one step.** FreeCAD's Python
API is the real interface; the typed dispatchers wrap a fraction of it, and each
extra call is another UI freeze (see `efficiency.md`). `fcbuild` exists so this
does not mean pasting boilerplate.

**Gaps and traps in the typed tools:**

- **No export operation exists.** STL/STEP must go through `execute_python` —
  `fcb.export_stl` / `fcb.export_step`.
- **`partdesign_operations` fillet and chamfer are interactive.** They return
  `{"status": "awaiting_selection", "operation_id": ...}` and wait for the user
  to pick edges in the GUI, then need `continue_selection`. Verified. For
  automated work use `fcb.fillet` / `fcb.chamfer`, which take edge indices you
  selected programmatically.
- **Primitive `name`** is honoured only since the 2026-07-26 patch. The reply
  always states the actual object name — read it rather than assuming.
- **`create_document`** is safe (it was always main-thread marshalled), but
  `fcb.doc(name)` reuses an open document of that name, which keeps a re-run
  idempotent instead of accumulating `Unnamed001`.
- **`screenshot`** returns base64 in the reply; prefer `fcb.shot(path)`.

## 3. Reply shapes and how they lie

Every reply is an envelope:

```json
{"success": true, "result": "<string>"}
```

- `success` reports only that the **round trip** worked.
- **A failed `execute_python` still returns `success: true`**, with the error as
  the result string: `"Python execution error: ..."`. Check for that prefix —
  and for a leading `"Error "` from the typed handlers, e.g.
  `"Base object not found: OuterCyl"`. See lessons-learned #2.
- `result` is always a **string**. `execute_python` returns `str(result)` if
  your code assigned a `result` variable, otherwise `"Code executed
  successfully"`. For structured data, assign JSON:
  `result = fcb.report()` or `result = json.dumps(...)`.
- Some handlers return a JSON string *inside* `result` (screenshot does), so
  those need a second parse.

The exec namespace is pre-seeded with `FreeCAD`, `FreeCADGui`, `doc` (the active
document at call time), and a `print` that redirects to the FreeCAD console.
Import anything else you need — including `json`.

## 4. Talking to the socket without MCP

Same channel, useful from a plain shell or when the MCP server is not connected:

```
send: {"tool": "<name>", "args": {...}}   → /tmp/freecad_mcp.sock (AF_UNIX)
recv: {"success": true, "result": "..."}
```

The server **keeps the connection open** after replying, so read until the
buffer parses as JSON — reading to EOF blocks until timeout (lessons-learned
#3). `fcsession.call(tool, args)` implements this correctly. Note the socket
file survives a crash, so test liveness by connecting, not by `os.path.exists`
(#12).

## 5. The full underlying tool list

The socket exposes more than the five dispatchers, reachable via
`fcsession.call()` (and some via the dispatchers' `operation` argument):

`activate_workbench, add_thickness, array_object, chamfer_edges,
clear_selection, common_objects, continue_selection, copy_object, create_box,
create_cone, create_cylinder, create_sketch, create_sphere, create_torus,
create_wedge, cut_objects, delete_object, draft_faces, execute_python,
fillet_edges, fit_all, fuse_objects, get_bounding_box, get_mass_properties,
get_screenshot, get_selection, get_volume, hide_object, hole_wizard,
linear_pattern, list_all_objects, loft_profiles, measure_distance,
mirror_feature, move_object, open_document, pad_sketch, part_operations,
partdesign_operations, polar_pattern, redo, revolution, rotate_object,
run_command, save_document, select_object, set_view, shell_solid, show_object,
sweep_path, thickness_faces, undo, view_control`

(`ai_agent` also routes but the agent is disabled in this build.) Treat this as
a map of what the addon *attempts*; anything load-bearing deserves a volume
check afterwards regardless of which route created it.
