#!/usr/bin/env python3
"""
install - set this skill up end to end, unattended.

Written to be run by an agent with nothing but the repo URL:

    git clone https://github.com/SalvatoreMastrangelo/freecad_skill ~/.claude/skills/freecad
    python3 ~/.claude/skills/freecad/scripts/install.py --json

It never prompts, never opens an editor, and is safe to re-run: every step
checks whether it is already done. Exit code 0 means the requested paths are
usable; non-zero means at least one step failed and `steps` says which.

What it does
    1. finds FreeCAD, proves its console binary imports FreeCAD, and rejects
       anything older than 1.0 - distro packages are often years behind (Ubuntu
       22.04 still ships 0.19.2), so "installed" is not the same as "usable"
    2. makes the skill discoverable at ~/.claude/skills/freecad (symlink if the
       clone lives elsewhere)
    3. installs the upstream MCP stack - the AI Copilot workbench into FreeCAD's
       own Mod directory, the bridge into ~/.freecad-mcp - from a PINNED commit,
       downloaded straight from GitHub. No npm, no Node.
    4. makes `mcp` importable for the bridge, in a venv if the system Python
       will not take a --user install
    5. applies patches/ (upstream crashes FreeCAD without them)
    6. registers the MCP server with Claude Code
    7. verifies each of the above and reports

Options
    --headless-only   stop after step 2: no MCP, no addon, no network
    --check           report what is and is not done, change nothing
    --json            machine-readable report on stdout (recommended for agents)
    --skip-upstream   do not download the addon/bridge (patch what is there)
    --skip-mcp-register   do not touch Claude Code's MCP config
    --install-freecad     install FreeCAD itself: on Linux the current official
                          AppImage from FreeCAD's releases, verified against its
                          published SHA256 and needing no root; brew cask on
                          macOS; the OS package manager only as a fallback, and
                          only if it needs no password

Environment overrides: FREECAD_BIN, FREECAD_CMD (binaries),
FREECAD_MCP_DIR (bridge dir), FREECAD_MOD_DIR (addon parent dir).
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SKILL_HOME = os.path.expanduser("~/.claude/skills/freecad")

# The commit patches/ was written against. Pinned deliberately: a moving HEAD
# would silently invalidate the patches, and the failure mode is FreeCAD dying
# mid-call rather than anything obvious.
UPSTREAM_REPO = "contextform/freecad-mcp"
UPSTREAM_SHA = "de4fed2a7a4352fcb0de60d2b784063c54eeb812"
UPSTREAM_TARBALL = "https://codeload.github.com/%s/tar.gz/%s" % (UPSTREAM_REPO, UPSTREAM_SHA)

BRIDGE_DIR = os.environ.get("FREECAD_MCP_DIR") or os.path.expanduser("~/.freecad-mcp")
BRIDGE = os.path.join(BRIDGE_DIR, "working_bridge.py")

# The skill's API floor. Below this there are no PartDesign Bodies as this skill
# uses them and no 1.x Python API, so an old FreeCAD is a hard failure rather
# than a degraded mode.
MIN_FREECAD = (1, 0)
FREECAD_RELEASES = "https://api.github.com/repos/FreeCAD/FreeCAD/releases/latest"

steps = []


def record(name, ok, detail, **extra):
    entry = {"step": name, "ok": bool(ok), "detail": detail}
    entry.update(extra)
    steps.append(entry)
    return entry


def run(cmd, timeout=300, env=None, cwd=None):
    """Run a command, never inheriting stdin - nothing may block on a prompt."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, cwd=cwd,
                           env=dict(os.environ, **(env or {})))
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "timed out after %ss" % timeout


# ----------------------------------------------------------------- 1. FreeCAD

def gui_binary():
    return os.environ.get("FREECAD_BIN") or shutil.which("freecad") or shutil.which("FreeCAD")


def headless_cmd():
    """The argv prefix that runs FreeCAD's console binary.

    AppImage builds ship one executable that takes `freecadcmd` as its first
    argument, so this is a list, not a path.
    """
    if os.environ.get("FREECAD_CMD"):
        return [os.environ["FREECAD_CMD"]]
    direct = shutil.which("freecadcmd") or shutil.which("FreeCADCmd")
    if direct:
        return [direct]
    gui = gui_binary()
    return [gui, "freecadcmd"] if gui else None


def freecad_probe():
    """Run a marked one-liner inside FreeCAD: version + its user app data dir.

    Asking FreeCAD where its Mod directory is beats guessing - 1.1 uses a
    versioned path (~/.local/share/FreeCAD/v1-1) that a hardcoded guess misses.
    """
    cmd = headless_cmd()
    if not cmd:
        return None
    code = ("import FreeCAD\n"
            "print('__FCPROBE__%s|%s' % ('.'.join(FreeCAD.Version()[:3]), "
            "FreeCAD.getUserAppDataDir()))\n")
    fd, path = tempfile.mkstemp(suffix=".py", prefix="fc_probe_")
    with os.fdopen(fd, "w") as fh:
        fh.write(code)
    try:
        rc, out, err = run(cmd + [path], timeout=180)
    finally:
        os.unlink(path)
    for line in (out + err).splitlines():
        if "__FCPROBE__" in line:
            version, appdata = line.split("__FCPROBE__", 1)[1].split("|", 1)
            return {"version": version.strip(), "appdata": appdata.strip(),
                    "cmd": cmd}
    return None


def parse_version(text):
    """'1.1.3' -> (1, 1, 3). Tolerates suffixes like '0.19.2+dfsg1'."""
    out = []
    for chunk in str(text).split("."):
        digits = ""
        for ch in chunk:
            if not ch.isdigit():
                break
            digits += ch
        if not digits:
            break
        out.append(int(digits))
    return tuple(out) or (0,)


def _arch_tag():
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x86_64"
    if m in ("aarch64", "arm64"):
        return "aarch64"
    return None


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _fetch(url, dest=None, timeout=120):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "freecad-skill-installer",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if dest is None:
            return r.read()
        with open(dest, "wb") as fh:
            shutil.copyfileobj(r, fh)
    return None


def _write_wrapper(exec_path):
    """Put `freecad` on PATH pointing at exec_path, preserving anything there."""
    bindir = os.path.expanduser("~/.local/bin")
    os.makedirs(bindir, exist_ok=True)
    wrapper = os.path.join(bindir, "freecad")
    if os.path.exists(wrapper) or os.path.islink(wrapper):
        backup = wrapper + ".bak-preskill"
        if not os.path.exists(backup):
            shutil.copy2(wrapper, backup)
        os.remove(wrapper)
    with open(wrapper, "w") as fh:
        fh.write('#!/bin/sh\n# installed by the freecad_skill installer\nexec "%s" "$@"\n'
                 % exec_path)
    os.chmod(wrapper, 0o755)
    return wrapper


def install_appimage():
    """Install the current official AppImage from FreeCAD's own releases.

    This, not the package manager, is the default on Linux, because distro
    packages are routinely years behind: Ubuntu 22.04 offers 0.19.2 - released
    2021, before every 1.x API this skill uses - and installs it without a
    murmur. The AppImage is the same build FreeCAD publishes on its download
    page, needs no root, and is checked against the SHA256 published beside it.

    Returns the path to run FreeCAD with, or None.
    """
    arch = _arch_tag()
    if arch is None or platform.system() != "Linux":
        return None
    try:
        release = json.loads(_fetch(FREECAD_RELEASES, timeout=60).decode())
    except Exception:
        return None

    assets = {a.get("name"): a.get("browser_download_url") for a in release.get("assets", [])}
    name = next((n for n in sorted(assets)
                 if n.endswith(".AppImage") and ("Linux-%s" % arch) in n), None)
    if not name:
        return None

    dest_dir = os.path.expanduser("~/Applications")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, name)

    if not os.path.exists(dest):
        part = dest + ".part"
        try:
            _fetch(assets[name], dest=part, timeout=1800)     # ~800 MB
        except Exception:
            if os.path.exists(part):
                os.unlink(part)
            return None
        os.replace(part, dest)

    # Verify against the hash published beside the asset. A truncated download
    # produces an AppImage that starts and then fails in ways that look like a
    # FreeCAD bug, so this is worth the few seconds it costs.
    sha_url = assets.get(name + "-SHA256.txt")
    if sha_url:
        try:
            published = _fetch(sha_url, timeout=60).decode().split()[0].strip()
        except Exception:
            published = None
        if published and len(published) == 64 and _sha256(dest) != published:
            os.unlink(dest)
            return None

    os.chmod(dest, 0o755)

    # Some sandboxes and minimal images have no FUSE, and an AppImage cannot
    # self-mount without it. Unpack once rather than paying extraction on every
    # run (--appimage-extract-and-run) or giving up.
    rc, out, err = run([dest, "freecadcmd", "-c", "import FreeCAD"], timeout=300)
    if rc != 0 and "fuse" in (out + err).lower():
        appdir = os.path.join(dest_dir, name + ".AppDir")
        if not os.path.exists(os.path.join(appdir, "AppRun")):
            tmp = tempfile.mkdtemp(prefix="fc_appimage_")
            try:
                if run([dest, "--appimage-extract"], timeout=900, cwd=tmp)[0] != 0:
                    return None
                shutil.rmtree(appdir, ignore_errors=True)
                shutil.move(os.path.join(tmp, "squashfs-root"), appdir)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        exec_path = os.path.join(appdir, "AppRun")
        if run([exec_path, "freecadcmd", "-c", "import FreeCAD"], timeout=300)[0] != 0:
            return None
        _write_wrapper(exec_path)
        return exec_path

    if rc != 0:
        return None
    _write_wrapper(dest)
    return dest


def install_via_package_manager():
    """Fallback only, and never trusted blindly - the caller re-checks the version.

    Current Fedora and Debian trixie do ship FreeCAD 1.x; jammy-era Ubuntu and
    its derivatives emphatically do not.
    """
    sysname = platform.system()
    if sysname == "Darwin":
        if shutil.which("brew"):
            return run(["brew", "install", "--cask", "freecad"], timeout=1800)[0] == 0
        return False
    if sysname != "Linux":
        return False

    sudo = []
    if os.geteuid() != 0:
        if shutil.which("sudo") and run(["sudo", "-n", "true"], timeout=15)[0] == 0:
            sudo = ["sudo", "-n"]
        else:
            return False           # would need a password: not unattended
    if shutil.which("apt-get"):
        run(sudo + ["apt-get", "update"], timeout=600)
        return run(sudo + ["apt-get", "install", "-y", "freecad"], timeout=1800,
                   env={"DEBIAN_FRONTEND": "noninteractive"})[0] == 0
    if shutil.which("dnf"):
        return run(sudo + ["dnf", "install", "-y", "freecad"], timeout=1800)[0] == 0
    if shutil.which("pacman"):
        return run(sudo + ["pacman", "-S", "--noconfirm", "freecad"], timeout=1800)[0] == 0
    return False


def _too_old(probe):
    return probe is not None and parse_version(probe["version"]) < MIN_FREECAD


def step_freecad(args):
    probe = freecad_probe()

    if (probe is None or _too_old(probe)) and args.install_freecad and not args.check:
        # AppImage first: it is current by construction and needs no root. The
        # package manager only gets a turn if that fails, and its result is
        # version-checked below like any other.
        installed = install_appimage()
        if installed:
            os.environ["FREECAD_BIN"] = installed
            os.environ.pop("FREECAD_CMD", None)
        elif not _too_old(probe):
            install_via_package_manager()
        probe = freecad_probe()

    hint = ("Get FreeCAD 1.0+: re-run with --install-freecad (fetches the official "
            "AppImage from FreeCAD's releases - no root, no package manager), or "
            "download it yourself from freecad.org/downloads.php and point "
            "FREECAD_BIN at it. Do NOT rely on your distro package without "
            "checking its version: Ubuntu 22.04 and its derivatives still ship "
            "0.19.2, which this skill cannot use.")

    if probe is None:
        record("freecad", False,
               "FreeCAD not found, or its console binary cannot import FreeCAD. " + hint)
        return None

    if _too_old(probe):
        record("freecad", False,
               "FreeCAD %s is too old - this skill needs %s+. (Found via %s.) %s"
               % (probe["version"], ".".join(str(n) for n in MIN_FREECAD),
                  " ".join(probe["cmd"]), hint),
               version=probe["version"])
        return None

    record("freecad", True, "FreeCAD %s via %s" % (probe["version"], " ".join(probe["cmd"])),
           version=probe["version"], appdata=probe["appdata"])
    return probe


# ------------------------------------------------------------------- 2. skill

def step_skill(args):
    """Claude Code discovers personal skills at ~/.claude/skills/<name>/SKILL.md."""
    target = os.path.join(SKILL_HOME, "SKILL.md")
    if os.path.exists(target) and os.path.samefile(
            os.path.realpath(SKILL_HOME), os.path.realpath(SKILL_DIR)):
        return record("skill", True, "installed at %s" % SKILL_HOME, path=SKILL_HOME)
    if os.path.exists(SKILL_HOME):
        return record("skill", False,
                      "%s already exists and is not this clone (%s). Move or remove "
                      "it, or clone there directly." % (SKILL_HOME, SKILL_DIR))
    if args.check:
        return record("skill", False, "would symlink %s -> %s" % (SKILL_HOME, SKILL_DIR))
    try:
        os.makedirs(os.path.dirname(SKILL_HOME), exist_ok=True)
        os.symlink(SKILL_DIR, SKILL_HOME)
    except OSError as e:
        return record("skill", False, "could not link %s -> %s: %s" % (SKILL_HOME, SKILL_DIR, e))
    return record("skill", True, "linked %s -> %s" % (SKILL_HOME, SKILL_DIR), path=SKILL_HOME)


# ---------------------------------------------------------------- 3. upstream

def _safe_members(tar, wanted_prefixes):
    """Yield only the members we asked for, with no path escapes.

    A tarball is untrusted input even from a pinned commit: reject absolute
    paths, `..`, and anything that is not a regular file or directory.
    """
    for m in tar.getmembers():
        parts = m.name.split("/", 1)
        rel = parts[1] if len(parts) > 1 else ""
        if not rel or not any(rel == p or rel.startswith(p + "/") for p in wanted_prefixes):
            continue
        if os.path.isabs(rel) or ".." in rel.split("/"):
            continue
        if not (m.isfile() or m.isdir()):
            continue
        yield m, rel


def step_upstream(args, probe):
    mod_parent = os.environ.get("FREECAD_MOD_DIR") or os.path.join(probe["appdata"], "Mod")
    addon_dir = os.path.join(mod_parent, "AICopilot")
    # Hand the resolved locations to apply_patches, which reads them from the
    # environment - FreeCAD's own appdata dir beats its guesses.
    os.environ["FREECAD_MOD_DIR"] = mod_parent
    os.environ["FREECAD_MCP_DIR"] = BRIDGE_DIR
    have_addon = os.path.exists(os.path.join(addon_dir, "socket_server.py"))
    have_bridge = os.path.exists(BRIDGE)

    if have_addon and have_bridge:
        return record("upstream", True, "already installed", addon=addon_dir, bridge=BRIDGE)
    if args.check:
        return record("upstream", False, "missing: %s" % ", ".join(
            ([] if have_addon else ["AICopilot addon"]) + ([] if have_bridge else ["bridge"])),
            addon=addon_dir, bridge=BRIDGE)
    if args.skip_upstream:
        return record("upstream", False, "not installed and --skip-upstream given",
                      addon=addon_dir, bridge=BRIDGE)

    tmp = tempfile.mkdtemp(prefix="freecad_mcp_")
    tarball = os.path.join(tmp, "upstream.tar.gz")
    try:
        try:
            with urllib.request.urlopen(UPSTREAM_TARBALL, timeout=180) as r, \
                    open(tarball, "wb") as fh:
                shutil.copyfileobj(r, fh)
        except Exception as e:
            return record("upstream", False, "download failed (%s): %s" % (UPSTREAM_TARBALL, e))

        extract = os.path.join(tmp, "x")
        with tarfile.open(tarball) as tar:
            for m, rel in _safe_members(tar, ["AICopilot", "working_bridge.py"]):
                dest = os.path.join(extract, rel)
                if m.isdir():
                    os.makedirs(dest, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                src = tar.extractfile(m)
                if src is None:
                    continue
                with src, open(dest, "wb") as fh:
                    shutil.copyfileobj(src, fh)

        src_addon = os.path.join(extract, "AICopilot")
        src_bridge = os.path.join(extract, "working_bridge.py")
        if not os.path.isdir(src_addon) or not os.path.exists(src_bridge):
            return record("upstream", False, "tarball did not contain the expected files")

        if not have_addon:
            os.makedirs(mod_parent, exist_ok=True)
            shutil.copytree(src_addon, addon_dir, dirs_exist_ok=True)
        if not have_bridge:
            os.makedirs(BRIDGE_DIR, exist_ok=True)
            shutil.copy2(src_bridge, BRIDGE)
            os.chmod(BRIDGE, 0o755)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return record("upstream", True, "installed %s @ %s" % (UPSTREAM_REPO, UPSTREAM_SHA[:12]),
                  addon=addon_dir, bridge=BRIDGE)


# --------------------------------------------------------------- 4. mcp / pip

# The upstream bridge is written against mcp 1.x: 2.0 removed the
# Server.list_tools() decorator it starts with, so it dies on launch. Only a
# 1.x install counts, and anything installed is pinned below 2.
MCP_REQUIREMENT = "mcp<2"


def _imports_mcp(python):
    return run([python, "-c", "from mcp.server import Server; Server.list_tools"],
               timeout=120)[0] == 0


def step_mcp_package(args):
    """Make `mcp` importable by the interpreter that will run the bridge.

    Order matters: an interpreter that already has it wins, then a --user
    install, then a dedicated venv. The venv is the fallback because a
    PEP 668 "externally managed" system Python refuses --user outright, and
    --break-system-packages is not something to do to someone's machine
    unattended.
    """
    if _imports_mcp(sys.executable):
        return record("mcp_package", True, "importable by %s" % sys.executable,
                      python=sys.executable)
    venv_python = os.path.join(BRIDGE_DIR, "venv", "bin", "python3")
    if os.path.exists(venv_python) and _imports_mcp(venv_python):
        return record("mcp_package", True, "importable by %s" % venv_python, python=venv_python)
    if args.check:
        return record("mcp_package", False, "mcp not importable by %s" % sys.executable,
                      python=sys.executable)

    rc, out, err = run([sys.executable, "-m", "pip", "install", "--user", MCP_REQUIREMENT],
                       timeout=900)
    if rc == 0 and _imports_mcp(sys.executable):
        return record("mcp_package", True, "pip install --user mcp", python=sys.executable)

    rc, out, err = run([sys.executable, "-m", "venv", os.path.join(BRIDGE_DIR, "venv")],
                       timeout=300)
    if rc == 0:
        run([venv_python, "-m", "pip", "install", "--upgrade", "pip"], timeout=600)
        rc, out, err = run([venv_python, "-m", "pip", "install", MCP_REQUIREMENT], timeout=900)
        if rc == 0 and _imports_mcp(venv_python):
            return record("mcp_package", True, "installed into venv %s" %
                          os.path.join(BRIDGE_DIR, "venv"), python=venv_python)
    return record("mcp_package", False,
                  "could not install mcp: %s" % (err or out or "unknown error").strip()[-400:],
                  python=sys.executable)


# ----------------------------------------------------------------- 5. patches

def step_patches(args):
    sys.path.insert(0, HERE)
    import apply_patches                                    # noqa: E402

    missing, patched, seen = [], [], set()
    for patch_name, marker, candidates in apply_patches.targets():
        for target in candidates:
            if not target or not os.path.exists(target):
                continue
            real = os.path.realpath(target)
            if real in seen:
                continue
            seen.add(real)
            st = apply_patches.state(target, marker)
            (patched if st == "patched" else missing).append(target)
    if not patched and not missing:
        return record("patches", False, "nothing to patch - the upstream stack is not installed")
    if not missing:
        return record("patches", True, "%d file(s) patched" % len(patched), files=patched)
    if args.check:
        return record("patches", False, "%d file(s) need patching" % len(missing), files=missing)

    rc = apply_patches.process("apply")
    if rc != 0:
        return record("patches", False, "apply_patches.py failed - see its output", files=missing)
    return record("patches", True, "patched %d file(s)" % len(missing), files=missing)


# ---------------------------------------------------------------- 6. register

def step_register(args):
    """Register the bridge with Claude Code, via its own CLI.

    Editing ~/.claude.json by hand races the running client; `claude mcp add` is
    the supported path and is already non-interactive.
    """
    claude = shutil.which("claude")
    if not claude:
        return record("mcp_register", False,
                      "`claude` CLI not on PATH. Register manually: "
                      "claude mcp add freecad --scope user -- python3 %s" % BRIDGE)

    rc, out, err = run([claude, "mcp", "list"], timeout=120)
    if rc == 0 and "freecad" in out:
        return record("mcp_register", True, "already registered", server="freecad")
    if args.check:
        return record("mcp_register", False, "not registered with Claude Code")
    if args.skip_mcp_register:
        return record("mcp_register", False, "not registered and --skip-mcp-register given")

    python = next((s.get("python") for s in steps if s["step"] == "mcp_package"), None) \
        or sys.executable
    rc, out, err = run([claude, "mcp", "add", "freecad", "--scope", "user",
                        "--", python, BRIDGE], timeout=120)
    if rc != 0:
        return record("mcp_register", False,
                      "claude mcp add failed: %s" % (err or out).strip()[-300:])
    return record("mcp_register", True, "registered `freecad` -> %s %s" % (python, BRIDGE),
                  server="freecad")


# ------------------------------------------------------------------ 7. verify

def step_verify(args, probe):
    """Prove the headless path actually builds geometry, not just that files exist."""
    if not probe:
        return record("verify_headless", False, "skipped: FreeCAD not found")
    code = ("import sys, os\n"
            "sys.path.insert(0, %r)\n"
            "import fcbuild as fcb\n"
            "d = fcb.doc('InstallCheck')\n"
            "c = fcb.cylinder(diameter=10, height=10)\n"
            "print('__FCVERIFY__%%.3f' %% c.Shape.Volume)\n" % HERE)
    fd, path = tempfile.mkstemp(suffix=".py", prefix="fc_verify_")
    with os.fdopen(fd, "w") as fh:
        fh.write(code)
    try:
        rc, out, err = run(probe["cmd"] + [path], timeout=300)
    finally:
        os.unlink(path)
    for line in (out + err).splitlines():
        if "__FCVERIFY__" in line:
            vol = float(line.split("__FCVERIFY__", 1)[1])
            ok = abs(vol - 785.398) < 1.0          # pi * 5^2 * 10
            return record("verify_headless", ok,
                          "built a 10x10 cylinder headless, volume %.3f mm3 "
                          "(expected 785.398)" % vol, volume=vol)
    return record("verify_headless", False,
                  "headless build produced no result: %s" % (err or out).strip()[-300:])


# --------------------------------------------------------------------- driver

def main(argv):
    ap = argparse.ArgumentParser(description="Unattended installer for the FreeCAD skill.")
    ap.add_argument("--check", action="store_true", help="report only, change nothing")
    ap.add_argument("--json", action="store_true", help="machine-readable report on stdout")
    ap.add_argument("--headless-only", action="store_true",
                    help="FreeCAD + skill only: no addon, no MCP, no network")
    ap.add_argument("--skip-upstream", action="store_true",
                    help="do not download the AI Copilot addon / bridge")
    ap.add_argument("--skip-mcp-register", action="store_true",
                    help="do not modify Claude Code's MCP configuration")
    ap.add_argument("--install-freecad", action="store_true",
                    help="install FreeCAD itself: the official AppImage on Linux (no root), "
                         "brew cask on macOS, package manager only as a fallback")
    args = ap.parse_args(argv)

    probe = step_freecad(args)
    step_skill(args)

    if not args.headless_only and probe:
        step_upstream(args, probe)
        step_mcp_package(args)
        step_patches(args)
        step_register(args)

    if probe:
        step_verify(args, probe)

    ok = all(s["ok"] for s in steps)
    live = all(s["ok"] for s in steps if s["step"] in
               ("upstream", "mcp_package", "patches", "mcp_register"))
    report = {
        "ok": ok,
        "headless_ready": bool(probe) and any(
            s["step"] == "verify_headless" and s["ok"] for s in steps),
        "live_session_ready": bool(probe) and not args.headless_only and live,
        "skill_dir": SKILL_DIR,
        "steps": steps,
        "next": ("Start FreeCAD (python3 %s launch), then reconnect the MCP server in "
                 "Claude Code (/mcp)." % os.path.join(HERE, "fcsession.py")) if ok else
                "Fix the failed steps above, then re-run. See INSTALL.md.",
    }

    if args.json:
        print(json.dumps(report, indent=1))
    else:
        for s in steps:
            print("%s %-14s %s" % ("[ok]  " if s["ok"] else "[FAIL]", s["step"], s["detail"]))
        print("\nheadless: %s   live session: %s" % (
            "ready" if report["headless_ready"] else "not ready",
            "ready" if report["live_session_ready"] else
            ("skipped" if args.headless_only else "not ready")))
        print(report["next"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
