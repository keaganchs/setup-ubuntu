# Patches for the upstream FreeCAD MCP stack

The live-session path of this skill runs on
[contextform/freecad-mcp](https://github.com/contextform/freecad-mcp) — the AI
Copilot workbench that lives inside FreeCAD, plus the `working_bridge.py` MCP
server that Claude Code talks to. **As shipped, that stack crashes FreeCAD the
moment Claude creates a document.** These patches fix that and three other
defects found while building real parts through it.

Apply them with:

```bash
python3 scripts/apply_patches.py            # --check to look first, --revert to undo
```

The applier is idempotent, backs up every file it touches to
`<file>.bak-preskill`, and needs no `patch` binary.

## Baseline

Written against upstream `de4fed2a7a43` (2025-08-15, the current HEAD at the
time of writing).

| File | md5 before | md5 after |
| --- | --- | --- |
| `working_bridge.py` | `90df564d0c84e013a07c2cac843a9b29` | `4dd953183be87362b8ab5ec6d005a466` |
| `AICopilot/socket_server.py` | `21d046e8431b98003f2baadf15c0577d` | `f71ca302c6440128ad2cda4f914d5c9a` |

If a hunk fails to apply, upstream has moved. The changes below are small and
self-contained enough to redo by hand.

## `socket_server.patch` — the addon, inside FreeCAD

1. **Document work is marshalled onto FreeCAD's main thread.** Upstream ran
   `execute_python` and `part_operations` on the per-connection socket worker
   thread. Creating a document there builds Qt view providers with the wrong
   thread affinity, and FreeCAD dies mid-call with
   `QObject: Cannot create children for a parent that is in a different thread`.
   Adds `run_in_gui_thread()`, which short-circuits when already on the main
   thread so handlers can nest without deadlocking. (Lesson #1.)
2. **The main thread is woken by a queued Qt signal, not a 100 ms poll.**
   Upstream drained its task queue from `QTimer.singleShot(100, ...)`, so every
   call — including `1 + 1` — waited for the next tick. Measured inside
   FreeCAD's own Qt: 100.26 ms median → 0.08 ms. The timer stays as a fallback.
   (Lesson #14.)
3. **The six primitive creators honour the `name` argument** they already
   advertised in the MCP schema, instead of hardcoding `"Cylinder"` and leaving
   the follow-up boolean to fail with `Base object not found`. (Lesson #6.)
4. Screenshot, view and create-document handlers go through the same main-thread
   hop rather than each polling `gui_response_queue` on its own timeout.

## `working_bridge.patch` — the MCP server, outside FreeCAD

1. **Replies are read until the JSON parses.** Upstream used a single
   `recv(8192)`, which truncated every screenshot — a modest 800×600 PNG is
   ~13.5 KB base64-encoded. (Lesson #4.)
2. **FreeCAD is probed per call, not once at startup.** Upstream cached the
   probe and gated tool registration on it, so starting FreeCAD after Claude
   left only `check_freecad_connection` and `test_echo` available, with the
   connection check insisting FreeCAD was not running. (Lesson #5.)

## After an addon update

Updating or reinstalling upstream (`npx freecad-mcp-setup setup`) overwrites
these files and the crash comes straight back. Re-run the applier and restart
FreeCAD:

```bash
python3 scripts/apply_patches.py && python3 scripts/fcsession.py restart
```
