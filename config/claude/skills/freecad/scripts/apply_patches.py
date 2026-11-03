#!/usr/bin/env python3
"""
apply_patches - apply this skill's fixes to an installed FreeCAD MCP stack.

The upstream stack (contextform/freecad-mcp: the AI Copilot workbench plus the
`working_bridge.py` MCP server) has four defects that make it unusable for real
work - see `patches/README.md` and `references/lessons-learned.md` #1, #4, #5,
#6 and #14. This applies the fixes in `patches/`.

Pure standard library and no external `patch` binary, so it runs anywhere
FreeCAD does. It is idempotent: an already-patched file is left alone, and
every file it does touch is backed up first.

CLI:
    python3 apply_patches.py --check      # report state, change nothing
    python3 apply_patches.py              # apply what is missing
    python3 apply_patches.py --revert     # restore the backups

Re-run it after updating or reinstalling the addon - an update overwrites the
patched files and brings the crash straight back.
"""

import argparse
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH_DIR = os.path.join(os.path.dirname(HERE), "patches")
BACKUP_SUFFIX = ".bak-preskill"

def targets():
    """[(patch file, marker proving it is applied, candidate locations)].

    Read from the environment on every call rather than frozen at import, so
    FREECAD_MOD_DIR / FREECAD_MCP_DIR still work when this is driven as a
    module (install.py sets them from FreeCAD's own reported paths).
    """
    mod_dir = os.environ.get("FREECAD_MOD_DIR")
    mcp_dir = os.environ.get("FREECAD_MCP_DIR")
    return [
        ("working_bridge.patch", "def recv_response", [
            os.path.join(mcp_dir, "working_bridge.py") if mcp_dir else None,
            os.path.expanduser("~/.freecad-mcp/working_bridge.py"),
        ]),
        ("socket_server.patch", "def run_in_gui_thread", [
            # FreeCAD's user Mod dir, all the shapes it takes across platforms
            # and versions. A 1.1 install keeps BOTH ~/.local/share/FreeCAD/Mod
            # and .../v1-1/Mod, and loads from the versioned one - patch every
            # copy that exists so a restart cannot pick up an unpatched build.
            os.path.join(mod_dir, "AICopilot", "socket_server.py") if mod_dir else None,
            os.path.expanduser("~/.local/share/FreeCAD/Mod/AICopilot/socket_server.py"),
            os.path.expanduser("~/.local/share/FreeCAD/v1-1/Mod/AICopilot/socket_server.py"),
            os.path.expanduser("~/.FreeCAD/Mod/AICopilot/socket_server.py"),
            os.path.expanduser("~/Library/Application Support/FreeCAD/Mod/AICopilot/socket_server.py"),
            os.path.expanduser("~/Library/Preferences/FreeCAD/Mod/AICopilot/socket_server.py"),
            os.path.join(os.environ.get("APPDATA", ""), "FreeCAD", "Mod",
                         "AICopilot", "socket_server.py") if os.environ.get("APPDATA") else None,
        ]),
    ]


# --------------------------------------------------------------- diff engine

def parse_hunks(diff_text):
    """Split a unified diff into (start_line, before_lines, after_lines).

    `start_line` is the 1-based line the hunk claims to start at in the
    original file; it is only a hint, the search below tolerates drift.
    """
    hunks = []
    before = after = None
    start = 0
    for line in diff_text.splitlines():
        if line.startswith("@@"):
            if before is not None:
                hunks.append((start, before, after))
            # @@ -oldstart,oldcount +newstart,newcount @@
            old = line.split()[1]                  # '-36,20'
            start = int(old[1:].split(",")[0])
            before, after = [], []
        elif before is None:
            continue                               # file headers
        elif line.startswith("-"):
            before.append(line[1:])
        elif line.startswith("+"):
            after.append(line[1:])
        elif line.startswith(" "):
            before.append(line[1:])
            after.append(line[1:])
        elif line == "":
            before.append("")                      # context line stripped of
            after.append("")                       # its trailing space
        elif line.startswith("\\"):
            continue                               # "\ No newline at end of file"
    if before is not None:
        hunks.append((start, before, after))
    return hunks


def find_hunk(lines, block, hint):
    """Index where `block` occurs, searching outward from `hint`.

    Exact match only. A fuzzy match on a 130 KB source file is a good way to
    corrupt it silently, so a hunk that does not match is a hard failure.
    """
    if not block:
        return None
    limit = max(hint, len(lines) - hint) + 1
    for offset in range(limit):
        for i in (hint - offset, hint + offset):
            if 0 <= i <= len(lines) - len(block) and lines[i:i + len(block)] == block:
                return i
    return None


def apply_diff(text, diff_text):
    """Return `text` with the diff applied, or raise if a hunk does not fit."""
    lines = text.split("\n")
    hunks = parse_hunks(diff_text)
    # Back to front, so earlier hunks keep their line numbers valid.
    for start, before, after in reversed(hunks):
        at = find_hunk(lines, before, max(start - 1, 0))
        if at is None:
            raise ValueError("hunk at line %d does not match the target file" % start)
        lines[at:at + len(before)] = after
    return "\n".join(lines)


# ------------------------------------------------------------------- driver

def state(path, marker):
    if not os.path.exists(path):
        return "missing"
    with open(path, encoding="utf-8", errors="replace") as fh:
        return "patched" if marker in fh.read() else "unpatched"


def process(action):
    found_any = False
    failures = 0
    seen = set()

    for patch_name, marker, candidates in targets():
        patch_path = os.path.join(PATCH_DIR, patch_name)
        if not os.path.exists(patch_path):
            print("!! missing patch file: %s" % patch_path)
            failures += 1
            continue
        with open(patch_path, encoding="utf-8") as fh:
            diff_text = fh.read()

        for target in candidates:
            if not target or not os.path.exists(target):
                continue
            real = os.path.realpath(target)
            if real in seen:                    # env override naming a default path
                continue
            seen.add(real)
            found_any = True
            st = state(target, marker)
            backup = target + BACKUP_SUFFIX

            if action == "check":
                print("%-9s %s" % (st, target))
                continue

            if action == "revert":
                if os.path.exists(backup):
                    shutil.copy2(backup, target)
                    print("reverted  %s (from %s)" % (target, os.path.basename(backup)))
                else:
                    print("no backup %s - left as is" % target)
                continue

            if st == "patched":
                print("already   %s" % target)
                continue

            try:
                with open(target, encoding="utf-8") as fh:
                    original = fh.read()
                patched = apply_diff(original, diff_text)
            except Exception as e:
                print("FAILED    %s: %s" % (target, e))
                failures += 1
                continue

            if marker not in patched:
                print("FAILED    %s: patch applied but marker %r absent" % (target, marker))
                failures += 1
                continue

            if not os.path.exists(backup):
                shutil.copy2(target, backup)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(patched)
            print("patched   %s (backup: %s)" % (target, os.path.basename(backup)))

    if not found_any:
        print("No installed FreeCAD MCP stack found.")
        print("Install it first - see INSTALL.md - then re-run this.")
        return 1

    if failures:
        print("\n%d file(s) failed. The most likely cause is an upstream version these\n"
              "patches were not written against; see patches/README.md for what each\n"
              "change does, and apply them by hand." % failures)
        return 1

    if action == "apply":
        print("\nDone. Restart FreeCAD so it reloads the addon:\n"
              "  python3 %s restart" % os.path.join(HERE, "fcsession.py"))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--check", action="store_true", help="report state, change nothing")
    ap.add_argument("--revert", action="store_true", help="restore the pre-patch backups")
    args = ap.parse_args(argv)
    if args.check and args.revert:
        ap.error("--check and --revert are mutually exclusive")
    return process("check" if args.check else "revert" if args.revert else "apply")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
