# Handoff prompts

These are the copy-paste prompts given to a designer for first-time setup
and first-session testing. The sequence: install the Claude Code desktop
app → paste Prompt 1 there → fully restart the Claude desktop app → paste
Prompt 2 there.

## Prompt 1 — Setup (paste into the Claude Code app)

```
Set up this project on my computer: https://github.com/Exhibit-Connect/see-autodesk-3dsmax

Clone it (it's public — no GitHub account or login should ever be requested) and follow its docs/SETUP-ADMIN.md yourself: install anything it needs (Python, uv), run the dependency install, then run the installer for my installed version(s) of 3ds Max. Do as much as you can yourself — only ask me when you genuinely need a decision or a Windows admin approval. I'm a 3ds Max user, not a programmer, so explain what you're doing in plain language as you go.

Two special instructions:
1. Right after the dependency install (uv sync), do a quick health check: run `uv run --directory <repo folder> 3dsmax-mcp` once. If it starts and sits waiting, or complains about pipes / 3ds Max not running, that's healthy — stop it and move on. If it instead fails with "ModuleNotFoundError: No module named 'src'", the cause is a hidden .pth file in the project's virtual environment (.venv, under site-packages) — clear that file's hidden attribute and repeat the check before continuing.
2. When the installer registers with AI tools: register ONLY the Claude desktop app. Decline or skip every other tool it detects (Codex, Cursor, Gemini, etc.).

When you're finished, tell me exactly what to do next, including restarting the Claude desktop app.
```

## Prompt 2 — Testing (paste into the regular Claude desktop app after the restart)

```
You're connected to my 3ds Max through the see-autodesk-3dsmax tools. I'm a booth designer — expert in 3ds Max and V-Ray, not a programmer. We're testing the connection together, and I want you to actively FIX problems as we go, not just record them.

1. Work through the checklist in docs/VALIDATION.md from https://github.com/Exhibit-Connect/see-autodesk-3dsmax one step at a time. You run the tools; I confirm what I see in 3ds Max.
2. When a step fails, troubleshoot before moving on: read the error, and retry with corrected settings or property names — the vray_get_settings, vray_set_settings, and vray_node_properties tools can list what actually exists in my V-Ray version, so use them to find the right names. Try a reasonable alternative approach if a specific tool call misfires. Apply the same fix-it attitude to every V-Ray tool, not just checklist steps. Hard rules: never suggest turning off safe mode, never delete or replace anything scene-wide without asking me first, and when you need my eyes, tell me exactly where to look in 3ds Max.
3. Keep a running tally: PASSED / FIXED (and what the working fix was) / STILL BROKEN (with the exact error text).
4. At the end, write a summary I can send to Joseph: what worked, what you adapted (with the exact working settings so the code can be patched), and what's still broken.
```
