# Admin setup guide (Joseph)

How to install, verify, update, and remove the 3ds Max ↔ Claude connector
(`see-autodesk-3dsmax`) on a designer's Windows machine. Designers never run
any of this — every step in this document is yours.

Everything here was written against upstream release 1.0.6
(fork point `5dc0792`). Where a step depends on behavior we have not yet
exercised on a real machine, it is marked **verify on first install**.

## What gets installed (one paragraph)

Claude Desktop talks to a small Python program (the MCP server, launched
automatically by Claude via `uv`), which talks to a plugin inside 3ds Max
(a `.gup` native bridge, one build per Max version 2023–2027) over a named
pipe. A MAXScript fallback listener is also installed but only runs if
explicitly started inside Max. Nothing runs as a Windows service; if Max and
Claude are closed, nothing of this is running.

## Prerequisites (per machine)

1. Windows with **Autodesk 3ds Max 2023–2027** installed (any mix; V-Ray 5,
   6, or 7 if the machine renders — the tools detect what's present at
   runtime).
   - 3ds Max **2022 or older is not supported** by the native bridge. The
     TCP fallback might work but is untested in this fork — do not roll it
     out to a 2022 machine.
2. **Claude Desktop** installed and signed in (designers already have this).
3. **Python 3.10+** — https://www.python.org/ (check "Add python.exe to
   PATH" during install).
4. **uv** — https://docs.astral.sh/uv/ (or `pip install uv`). `uv` must be
   on PATH: Claude Desktop launches the server with the command `uv`, and
   the installer warns if it can't find it.
5. **git**, to clone the repo and pull updates.
6. Local admin rights on the machine — copying the bridge into
   `C:\Program Files\Autodesk\...` triggers a UAC elevation prompt.

## Per-machine install

Open PowerShell:

```powershell
git clone https://github.com/Exhibit-Connect/see-autodesk-3dsmax.git
cd see-autodesk-3dsmax
uv sync
```

Pick a stable folder (e.g. `C:\Tools\see-autodesk-3dsmax`) — the Claude
Desktop registration points at this folder by absolute path, so don't move
it afterwards (if you must, re-run `install.py` from the new location).

### Health check (right after `uv sync`, before the installer)

Run the server once from the repo folder, the same way Claude Desktop will
launch it:

```powershell
uv run --directory . 3dsmax-mcp
```

- **Healthy:** the process starts and sits there waiting for a client
  (Ctrl+C to stop it), **or** it errors about Windows pipes / 3ds Max not
  running. Either way, move on to the installer.
- **Failure to catch:** `ModuleNotFoundError: No module named 'src'`.
  Cause: `uv sync` installs this repo in editable mode via a `.pth` file
  in the venv's site-packages (`_editable_impl_3dsmax_mcp.pth`), and that
  file can be written with the **hidden** attribute set — Python 3.13+
  silently ignores hidden `.pth` files (a CPython security feature; it
  applies to both Windows `FILE_ATTRIBUTE_HIDDEN` and macOS `UF_HIDDEN`).
  Fix: clear the hidden attribute, then rerun the check:

  ```powershell
  attrib -h .venv\Lib\site-packages\_editable_impl_3dsmax_mcp.pth
  ```

  Don't skip this check — left broken, this surfaces much later (and
  confusingly) as "Claude Desktop can't see the connector".

### Run the installer

```powershell
uv run python install.py
```

The installer (`install.py`) does five things, in order:

1. **User config** → `%LOCALAPPDATA%\3dsmax-mcp\mcp_config.ini` (template on
   first install; **preserved** on re-runs, so `safe_mode = true` and any
   local edits stick). Also copies `.env` template and the agent skill file
   there.
2. **Native bridge** → copies the matching `native\bin\mcp_bridge_<year>.gup`
   to `<Max folder>\plugins\mcp_bridge.gup`. Expect a UAC prompt. If no
   prebuilt bridge exists for that Max year it says SKIP and falls back to
   MAXScript-only — treat a SKIP as a failed install and stop.
3. **MAXScript listener** → `<Max folder>\scripts\mcp\mcp_server.ms` and
   `<Max folder>\scripts\startup\mcp_autostart.ms` (the TCP fallback; it is
   opt-in at runtime and does not start by itself).
4. **Agent skill** → builds the skill files; when prompted "Where should
   skills be installed?" choose **2) Global only** (the default).
5. **Registration with Claude Desktop** — see next section.

### Machines with more than one Max version

The installer detects all installed Max versions but installs the bridge
into **one** Max version per run (it prompts you to pick when several are
found). If a designer actively uses two Max versions, run
`uv run python install.py` once per version, choosing a different one each
time. Steps 1, 4, and 5 are repeat-safe.

## Registering with Claude Desktop

> **Note — the installer registers everywhere.** `install.py`
> auto-registers the server with **every** AI agent tool it finds on the
> machine: Claude Desktop, the Claude Code CLI, Codex, Cursor, and Gemini.
> On designer machines the recommendation is to register **only the Claude
> desktop app** — decline/skip the others, and remove any entries it added
> to the other tools' configs.

Upstream claims auto-registration. Reading the installer source, what it
actually does:

- Writes a `3dsmax-mcp` server entry (`uv run --directory "<repo path>"
  3dsmax-mcp`) into every Claude Desktop config file it finds:
  - `%APPDATA%\Claude\claude_desktop_config.json` (standalone install)
  - `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude\claude_desktop_config.json`
    (Microsoft Store install)
  - It creates the file/folder if missing and leaves other entries alone.
- Additionally, if a `claude` command-line tool happens to be on PATH it
  runs `claude mcp add ...`; on designer machines it usually won't be —
  that's fine, the config-file write above is the one that matters.
- It does **not** restart Claude Desktop. **Fully quit Claude Desktop
  (system tray icon → Quit, not just closing the window) and reopen it**
  before testing, or it won't pick up the new entry.

**Verify on first install:** that the entry shows up in Claude Desktop
(Settings → Developer / connectors list shows `3dsmax-mcp` running). If the
installer printed `SKIP` for Claude Desktop or the entry doesn't appear, add
it manually — open the config file above and merge in:

```json
{
  "mcpServers": {
    "3dsmax-mcp": {
      "command": "uv",
      "args": ["run", "--directory", "C:/Tools/see-autodesk-3dsmax", "3dsmax-mcp"]
    }
  }
}
```

(Use the real repo path. See upstream's [docs/ADVANCED.md](ADVANCED.md) for
other clients.)

## 5-minute smoke test

Do this before handing the machine back:

1. **Restart 3ds Max** (required so it loads the new bridge plugin). Open
   any scene, or create a box in an empty one.
2. Fully restart Claude Desktop (quit from the tray, reopen).
3. In a new Claude conversation, ask: **"What's in my 3ds Max scene right
   now?"** — Claude should list the actual scene contents. First response
   can take ~10–20 seconds while the server starts.
4. Ask: **"Is V-Ray available as the renderer on this machine?"** — Claude
   should report whether V-Ray is installed, its version, and whether it's
   the active production renderer (on machines that have V-Ray).
5. Optional deeper pass: run the first few steps of
   [VALIDATION.md](VALIDATION.md). Run the full checklist at least once on
   the pilot machine.

If step 3 fails: confirm Max was restarted after install, only one Max
window is open, and `uv` is on PATH (open a new PowerShell, run `uv
--version`). If several Max windows must stay open, run the **MCP Claim
This Max** macro in the window Claude should control.

## Update procedure

```powershell
cd see-autodesk-3dsmax
git pull
uv sync
uv run python install.py
```

Then restart 3ds Max and fully restart Claude Desktop. Config in
`%LOCALAPPDATA%\3dsmax-mcp\` is preserved across updates. On multi-Max-
version machines, re-run the installer once per Max version as above.

## Uninstall procedure

1. Delete `<Max folder>\plugins\mcp_bridge.gup` (each Max version it was
   installed into; needs admin).
2. Delete `<Max folder>\scripts\mcp\mcp_server.ms` and
   `<Max folder>\scripts\startup\mcp_autostart.ms`.
3. Delete the folder `%LOCALAPPDATA%\3dsmax-mcp`.
4. Edit `%APPDATA%\Claude\claude_desktop_config.json` (and the Store-install
   path if present) and remove the `"3dsmax-mcp"` entry from `"mcpServers"`.
5. Delete the cloned repo folder. Restart Max and Claude Desktop.

## Safety notes

- `safe_mode = true` is the shipped default in
  `%LOCALAPPDATA%\3dsmax-mcp\mcp_config.ini`. **Leave it on** on every
  designer machine. It blocks the obviously dangerous script shapes (shell
  commands, file deletion) — it is an accident-preventer, not a sandbox
  (details in [ADVANCED.md](ADVANCED.md)).
- No secrets are needed for the Claude Desktop setup. Ignore the `.env` /
  API-key steps in upstream docs — those are only for upstream's
  experimental in-Max chat, which we don't use.
