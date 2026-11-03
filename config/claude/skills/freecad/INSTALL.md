# Installation

## Unattended (one command)

For an agent, a container, or anyone who would rather not read the rest of this
file. It never prompts, and it is safe to re-run:

```bash
git clone https://github.com/SalvatoreMastrangelo/freecad_skill ~/.claude/skills/freecad
python3 ~/.claude/skills/freecad/scripts/install.py --json
```

That finds FreeCAD, installs the upstream MCP stack from a pinned commit
(direct from GitHub — no npm, no Node), makes `mcp` importable, applies the
patches, registers the MCP server with Claude Code, and finishes by **building a
cylinder headless and checking its volume** — so a `0` exit means the pipeline
actually works, not just that files landed.

It reports JSON:

```jsonc
{ "ok": true,
  "headless_ready": true,          // FreeCAD builds geometry from this skill
  "live_session_ready": true,      // Claude can drive the FreeCAD window too
  "steps": [ { "step": "freecad", "ok": true, "detail": "FreeCAD 1.1.3 via ..." }, ... ],
  "next": "..." }                  // what to do next, or how to fix what failed
```

Exit `0` = every requested step succeeded. Exit `1` = read `steps` for the one
that did not; each failure carries the command that fixes it.

| Flag | Effect |
| --- | --- |
| `--check` | Report state, change nothing. |
| `--json` | Machine-readable report on stdout. |
| `--headless-only` | FreeCAD + skill only: no addon, no MCP, no network. |
| `--install-freecad` | Install FreeCAD itself: the current official AppImage on Linux (no root, SHA256-verified), brew cask on macOS. The OS package manager is a fallback only, and its result is version-checked like any other. |
| `--skip-upstream` / `--skip-mcp-register` | Leave the upstream stack / Claude Code's MCP config alone. |

The one thing it will not do on its own is install FreeCAD itself: that needs
root. Without `--install-freecad` it stops at the first step and tells you the
command for your platform.

The rest of this file is the same thing done by hand.

---

Two paths, and you can stop after the first one if it is all you need:

- **Headless only** — FreeCAD + this skill. Claude builds parts with
  `freecadcmd`, exports STL/STEP, and never opens a window. Two steps, nothing
  to configure.
- **Live session** — everything above, plus Claude driving the FreeCAD window
  you are looking at. Adds the AI Copilot workbench, an MCP server, and
  [the patches](patches/README.md) that stop it crashing.

Everything is local. No account, no API key, no network at runtime.

---

## Requirements

| | Needed for | Notes |
| --- | --- | --- |
| [FreeCAD](https://www.freecad.org/downloads.php) 1.0+ | both paths | Tested on 1.1.3. Enforced — the installer rejects anything older, and distro packages often are (see step 1). |
| [Claude Code](https://docs.claude.com/en/docs/claude-code) | both paths | The skill is loaded from `~/.claude/skills/`. |
| Python 3.9+ | both paths | System Python, for the client scripts. This skill itself needs **no third-party packages** — standard library only. |
| `mcp` (pip) | live session | The upstream MCP bridge imports it. |
| Node.js + npm | live session, manual setup only | Runs upstream's own installer. `scripts/install.py` does not need it — it fetches the pinned commit from GitHub directly. |

Linux and macOS are the tested platforms. On Windows the MCP bridge listens on
`localhost:23456` instead of a Unix socket, so the Claude-facing tools work but
`scripts/fcsession.py` (`status` / `launch` / `restart`) does not — use the
FreeCAD window directly.

---

## Headless path

### 1. Install FreeCAD

**Check your distro's version before you install it.** FreeCAD packages lag
badly: Ubuntu 22.04 and its derivatives still offer **0.19.2** — released in
2021, before every 1.x API this skill uses — and `apt install freecad` puts it
on your machine without a word of warning.

```bash
apt-cache policy freecad        # Debian/Ubuntu: is the candidate 1.0 or better?
dnf info freecad                # Fedora
```

If it is 1.0+, the package is fine. Otherwise use the official AppImage, which
is always the current release and needs no root:

```bash
# Linux — or just let the installer do exactly this: install.py --install-freecad
mkdir -p ~/Applications && cd ~/Applications
curl -LO https://github.com/FreeCAD/FreeCAD/releases/latest/download/FreeCAD_1.1.3-Linux-x86_64-py311.AppImage
chmod +x FreeCAD_*.AppImage

# macOS — the cask tracks the current release
brew install --cask freecad
```

(Check [FreeCAD's releases](https://github.com/FreeCAD/FreeCAD/releases/latest)
for the current filename, or use `--install-freecad`, which resolves it from the
release API and verifies the download against the published SHA256.)

FreeCAD ships two binaries: `freecad` (GUI) and `freecadcmd` (console). **The
AppImage puts neither on your PATH**, and takes `freecadcmd` as its first
argument instead — `./FreeCAD.AppImage freecadcmd script.py`. The skill handles
that automatically; a wrapper on your PATH keeps it simple either way:

```bash
mkdir -p ~/.local/bin && cat > ~/.local/bin/freecad <<'EOF'
#!/bin/sh
exec "$HOME/Applications/FreeCAD_1.1.3-x86_64.AppImage" "$@"
EOF
chmod +x ~/.local/bin/freecad
```

If your binaries live somewhere unusual, point the skill at them with
`FREECAD_BIN` (GUI) and `FREECAD_CMD` (console).

### 2. Install this skill

```bash
git clone https://github.com/SalvatoreMastrangelo/freecad_skill ~/.claude/skills/freecad
```

`~/.claude/skills/<name>` makes it a **personal** skill, available in every
project. Clone to `<your-repo>/.claude/skills/freecad` instead to scope it to
one project and commit it with your code.

### 3. Verify

```bash
python3 ~/.claude/skills/freecad/scripts/fcsession.py headless \
  -c "import FreeCAD; print('ok', FreeCAD.Version()[0]+'.'+FreeCAD.Version()[1])"
```

`ok 1 1` (under a banner of FreeCAD startup noise) means you are done. Ask
Claude for "a 20 mm ring with a 6 mm bore, exported as STL" and it will build it
without a window.

---

## Live-session path

Continue from the steps above.

### 4. Install the upstream MCP stack

The workbench that runs inside FreeCAD and the MCP server that Claude talks to
both come from [contextform/freecad-mcp](https://github.com/contextform/freecad-mcp).
Its installer handles both:

```bash
pip install --user mcp
npm install -g freecad-mcp-setup@latest
npx freecad-mcp-setup setup
```

That installs the AI Copilot workbench into FreeCAD's user `Mod` directory,
drops the bridge at `~/.freecad-mcp/working_bridge.py`, and registers the MCP
server with Claude Code.

**The `mcp` package must be importable by the interpreter that runs the
bridge** — the same `python3` named in your MCP config, which is your system
Python, not FreeCAD's:

```bash
python3 -c "import mcp; print('mcp ok')"
```

### 5. Register the MCP server (if the installer did not)

```bash
claude mcp add freecad --scope user -- python3 ~/.freecad-mcp/working_bridge.py
claude mcp list          # should show: freecad
```

For Claude Desktop, add the equivalent to its config file by hand:

```json
{ "mcpServers": { "freecad": {
    "command": "python3",
    "args": ["/home/YOU/.freecad-mcp/working_bridge.py"] } } }
```

### 6. Apply the patches — not optional

Upstream, as shipped, **kills FreeCAD the first time Claude creates a
document**: it mutates the document from a socket worker thread, and Qt view
providers must be built on the main thread. Three other defects ride along —
truncated screenshots, tools vanishing if FreeCAD starts after Claude, and
ignored object names. All four are fixed here:

```bash
python3 ~/.claude/skills/freecad/scripts/apply_patches.py --check   # look first
python3 ~/.claude/skills/freecad/scripts/apply_patches.py           # apply
```

It is idempotent, backs up everything it touches to `<file>.bak-preskill`, and
`--revert` puts it all back. What each change does and why:
[`patches/README.md`](patches/README.md).

> Re-run this after every upstream update — an update overwrites the patched
> files and brings the crash back.

### 7. Verify end to end

```bash
python3 ~/.claude/skills/freecad/scripts/fcsession.py launch   # starts FreeCAD, waits for the socket
python3 ~/.claude/skills/freecad/scripts/fcsession.py status
```

`{"running": true, ...}` means the socket is answering. Then, in Claude Code:

```
/mcp                       → freecad connected
Check the FreeCAD connection
/freecad a 20mm cube, show me the isometric view
```

A cube should appear in your FreeCAD window.

---

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| Claude offers only `check_freecad_connection` and `test_echo` | The bridge is running pre-patch code, or was started before FreeCAD. Apply the patches, then reconnect the MCP server with `/mcp`. |
| FreeCAD dies mid-call, Qt "different thread" warnings | The addon is unpatched — an update reverted it. `apply_patches.py`, then `fcsession.py restart`. |
| `freecad` MCP server shows as failed in `/mcp` | The bridge cannot import `mcp`. Check with the interpreter from your MCP config: `python3 -c "import mcp"`. |
| `fcsession.py status` says `running: false` with FreeCAD open | The AI Copilot workbench is not installed or did not start. Check FreeCAD's Report view for `AICopilot Workbench loading...`, and `/tmp/freecad_session.log`. |
| `headless` reports "command not found" | `freecadcmd` is not on your PATH (normal for an AppImage). Set `FREECAD_BIN` to your AppImage, or add the wrapper script from step 1. |
| Every call takes ~100 ms | The addon is unpatched — that is the old polling timer. See patch note 2. |
| A build prints nothing and exits 0 | A `if __name__ == "__main__":` guard never fires under `freecadcmd`. See `references/lessons-learned.md` #15. |

## Uninstall

```bash
python3 ~/.claude/skills/freecad/scripts/apply_patches.py --revert   # un-patch upstream
rm -rf ~/.claude/skills/freecad                                      # remove the skill
claude mcp remove freecad --scope user                               # unregister the bridge
```

Upstream's own files (`~/.freecad-mcp`, the `AICopilot` folder in FreeCAD's
`Mod` directory) are removed by deleting those directories.
