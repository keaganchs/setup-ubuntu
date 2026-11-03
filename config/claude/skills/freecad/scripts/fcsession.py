#!/usr/bin/env python3
"""
fcsession - manage the FreeCAD session from OUTSIDE FreeCAD.

The MCP tools can only talk to a FreeCAD that is already running with the AI
Copilot workbench. This module covers the cases they cannot reach:

  * is FreeCAD up, and is the socket actually answering?
  * start it (or restart it) and wait until the socket is live
  * run a build with NO GUI at all, via freecadcmd

Use headless for batch work - generating a family of variants, converting a
directory of files, running in CI. It does not touch the user's open session,
does not block their UI, and needs no display. Use the live MCP session when
the user wants to SEE the model, which is most of the time.

CLI:
    python3 fcsession.py status
    python3 fcsession.py launch          # start if not already running
    python3 fcsession.py restart         # kill and relaunch (reloads addon code)
    python3 fcsession.py headless build.py
    python3 fcsession.py headless -c "import FreeCAD; print(FreeCAD.Version())"
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

SOCKET_PATH = "/tmp/freecad_mcp.sock"


# ------------------------------------------------------------------ liveness

def is_running(socket_path=SOCKET_PATH, timeout=1.0):
    """True only if the socket ACCEPTS a connection.

    Checking os.path.exists is not enough: a crashed FreeCAD leaves the socket
    file behind, so the file existing proves nothing about whether anyone is
    listening.
    """
    if not os.path.exists(socket_path):
        return False
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(socket_path)
        s.close()
        return True
    except OSError:
        return False


def call(tool, args=None, socket_path=SOCKET_PATH, timeout=120.0):
    """Send one command to the running FreeCAD and return the parsed reply.

    Only needed when the MCP tools are unavailable (not connected, or you are
    in a plain shell) - they are the same channel. Note the server keeps the
    connection open after replying, so read until the buffer parses as JSON;
    reading to EOF just blocks until the timeout.
    """
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(socket_path)
    s.send(json.dumps({"tool": tool, "args": args or {}}).encode())
    buf = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        buf += chunk
        try:
            return json.loads(buf.decode())
        except ValueError:
            continue
    s.close()
    raise RuntimeError("incomplete reply from FreeCAD: %r" % buf[:200])


# ------------------------------------------------------------------- launch

def _gui_binary():
    return os.environ.get("FREECAD_BIN") or shutil.which("freecad") or "freecad"


def launch(wait=40, socket_path=SOCKET_PATH):
    """Start FreeCAD detached and wait for the socket to answer.

    setsid + nohup so it outlives this process; the log is kept so a failed
    start can be diagnosed instead of vanishing.
    """
    if is_running(socket_path):
        return {"started": False, "reason": "already running"}

    if os.path.exists(socket_path):
        os.unlink(socket_path)          # stale file from a crash; the addon
                                        # also unlinks, this just avoids races

    log = os.path.join(tempfile.gettempdir(), "freecad_session.log")
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    with open(log, "wb") as fh:
        subprocess.Popen([_gui_binary()], stdout=fh, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True, env=env)

    deadline = time.time() + wait
    while time.time() < deadline:
        if is_running(socket_path):
            return {"started": True, "waited_s": round(wait - (deadline - time.time()), 1),
                    "log": log}
        time.sleep(0.5)
    return {"started": False, "reason": "socket never came up within %ss" % wait,
            "log": log, "hint": "check the log; the AI Copilot workbench must be installed"}


def restart(wait=40, socket_path=SOCKET_PATH):
    """Kill FreeCAD and start it again - the way to pick up edited addon code,
    since FreeCAD caches Python modules for the life of the process.

    Note the bracket in the pkill pattern. `pkill -f freecad` matches on the
    full command line, which includes pkill's OWN command line, so the plain
    form kills the very shell running it. 'freeca[d]' cannot match itself.
    """
    subprocess.run(["pkill", "-f", "usr/bin/freeca[d]"], capture_output=True)
    subprocess.run(["pkill", "-f", "FreeCAD.*AppImag[e]"], capture_output=True)
    time.sleep(2)
    return launch(wait=wait, socket_path=socket_path)


# ----------------------------------------------------------------- headless

def _headless_cmd():
    """freecadcmd, however it is packaged on this machine.

    AppImage builds do not put freecadcmd on PATH - the single AppImage takes
    it as its first argument to select the console binary.
    """
    if os.environ.get("FREECAD_CMD"):
        return [os.environ["FREECAD_CMD"]]
    direct = shutil.which("freecadcmd")
    if direct:
        return [direct]
    return [_gui_binary(), "freecadcmd"]


def run_headless(code=None, script=None, timeout=600):
    """Run FreeCAD Python with no GUI. Returns {ok, stdout, stderr, returncode}.

    Either pass `code` (a string, written to a temp file) or `script` (a path).
    fcbuild works here too - its GUI calls degrade to no-ops - so the same build
    script can run live or headless without edits.
    """
    tmp = None
    if script is None:
        if code is None:
            raise ValueError("pass code= or script=")
        fd, tmp = tempfile.mkstemp(suffix=".py", prefix="fc_headless_")
        with os.fdopen(fd, "w") as fh:
            fh.write(code)
        script = tmp
    try:
        proc = subprocess.run(_headless_cmd() + [script], capture_output=True,
                              text=True, timeout=timeout)
        return {"ok": proc.returncode == 0, "returncode": proc.returncode,
                "stdout": proc.stdout, "stderr": proc.stderr}
    finally:
        if tmp:
            os.unlink(tmp)


# ---------------------------------------------------------------------- CLI

def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd = argv[0]

    if cmd == "status":
        up = is_running()
        info = {"running": up, "socket": SOCKET_PATH,
                "socket_file_exists": os.path.exists(SOCKET_PATH)}
        if up:
            try:
                info["documents"] = call("view_control", {"operation": "list_objects"})
            except Exception as e:
                info["probe_error"] = str(e)
        print(json.dumps(info, indent=1))
        return 0 if up else 1

    if cmd == "launch":
        print(json.dumps(launch(), indent=1))
        return 0

    if cmd == "restart":
        print(json.dumps(restart(), indent=1))
        return 0

    if cmd == "headless":
        rest = argv[1:]
        if rest and rest[0] == "-c":
            r = run_headless(code=" ".join(rest[1:]))
        elif rest:
            r = run_headless(script=rest[0])
        else:
            print("usage: fcsession.py headless <script.py> | -c '<code>'")
            return 2
        sys.stdout.write(r["stdout"])
        sys.stderr.write(r["stderr"])
        return r["returncode"]

    print("unknown command: %s" % cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
