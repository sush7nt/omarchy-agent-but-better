# omarchy-agent-but-better

A drop-in local replacement (`sush7nt.agents`) for Omarchy's built-in `omarchy.agents` topbar usage widget, fixing Antigravity (`agy`) unified-session detection, fixing Gemini sign-in from the panel, and adding full multi-account Gemini (`agy`) support.

## What's fixed over stock `omarchy.agents`

1. **Unified Antigravity (`agy`) session support** ([bin/usage-agy](bin/usage-agy), [bin/agy-accounts.py](bin/agy-accounts.py))
   - Checks `agy`'s unified Secret Service keyring slot (`service="gemini"`, `username="antigravity-unified"`) and file fallback (`~/.gemini/antigravity-cli/antigravity-oauth-token-unified`) before falling back to the legacy `antigravity` slot, with an `agy login --status` fallback.
   - Stops the widget from silently falling back to stale `omp` / `pi` / `opencode` credentials when your main `agy` CLI uses a unified Google session (`~/.gemini/antigravity-unified-session`).
2. **Working Gemini sign-in from the topbar panel** ([bin/account-add](bin/account-add))
   - Uses `agy login` instead of legacy `agy acp --login` (which immediately aborts on unified sessions with `unified Google session is active; run 'agy login' to sign in again`).
3. **Multi-account Gemini (`agy`) support** ([bin/agy-accounts.py](bin/agy-accounts.py), [bin/usage-agy](bin/usage-agy), [bin/account-add](bin/account-add), [Panel.qml](Panel.qml))
   - Adds additional Gemini accounts right from **`+` → `Gemini`** in a private browser window using isolated homes under `~/.local/state/omarchy/agents/accounts/agy/<id>/` with `AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1`, keeping your primary OS keyring and `$HOME` untouched.
   - Reads live quota only through the official `agy -p /usage` interface. Accounts signed in only through `omp`, `pi`, or `opencode` must be added through **`+` → `Gemini`** for live quotas; supported local transcript statistics are still counted.
   - If the CLI is unavailable, the widget reports that limits are unavailable (or shows the last CLI result as stale); no direct quota API fallback is used.
   - Supports per-account live 5-hour/weekly usage meters, in-place renaming, starring/switching, re-authentication, launching (`bin/agy-exec`), and forgetting (`bin/account-remove`).
   - All other providers (`claude`, `codex`, `copilot`, `cursor`, `opencode`, etc.) delegate directly to stock Omarchy collectors and account scripts.

---

## Ways to Install

Because `manifest.json` declares `"omarchy": { "clonedFrom": "omarchy.agents" }`, enabling `sush7nt.agents` automatically swaps out the built-in `omarchy.agents` widget in place on your bar while preserving your existing widget settings and IPC target (`omarchy-shell omarchy.agents ...`). No files under `/usr/share/omarchy/` or `/usr/bin/` are modified.

### Option 1: Install with `omarchy plugin add` (Recommended)

```bash
omarchy plugin add https://github.com/sush7nt/omarchy-agent-but-better.git --enable
```

Refresh Gemini usage immediately (optional — otherwise refreshes on panel open or next poll):

```bash
~/.config/omarchy/plugins/sush7nt.agents/bin/usage-update --force agy
```

To update later:

```bash
omarchy plugin update sush7nt.agents
```

### Option 2: Clone locally & install via symlink (Best for hacking/customizing)

```bash
git clone https://github.com/sush7nt/omarchy-agent-but-better.git ~/Work/omarchy-agents
cd ~/Work/omarchy-agents
./install.sh
```

`install.sh` symlinks `~/.config/omarchy/plugins/sush7nt.agents` → your local checkout, validates the manifest, rescans plugins, swaps `sush7nt.agents` onto your bar, and triggers an immediate `agy` usage refresh. Any edits you make in the checkout hot-reload automatically in `omarchy-shell`.

### Option 3: Manual clone into `~/.config/omarchy/plugins/`

```bash
git clone https://github.com/sush7nt/omarchy-agent-but-better.git ~/.config/omarchy/plugins/sush7nt.agents
omarchy plugin validate ~/.config/omarchy/plugins/sush7nt.agents
omarchy-shell shell rescanPlugins
omarchy plugin enable sush7nt.agents
~/.config/omarchy/plugins/sush7nt.agents/bin/usage-update --force agy
```

---

## Using Multi-Account Gemini

1. Open the Agents panel from your topbar.
2. Your primary `agy` sign-in appears as **Gemini Main** with live 5-hour and weekly limits.
3. Click **`+` → `Gemini`**, give the extra account a label (e.g., `Work` or `Spam`), and sign in inside the private browser window that opens.
4. Click an account's name to rename it inline, click its star to switch the active Gemini account (new `agy` terminals automatically follow via `~/.local/state/omarchy/agent-accounts/bin/agy`), click **`>_`** to launch `agy` on that account, or remove it from the panel.

### Where state is stored

- Account registry (display-safe metadata only — no tokens): `~/.local/state/omarchy/agents/accounts/agy.json` (`0600`)
- Added isolated `agy` homes & file-backed tokens: `~/.local/state/omarchy/agents/accounts/agy/<id>/` (`0700`)
- Usage record consumed by the panel: `~/.local/state/omarchy/agents/usage/agy.json` (`0600`)

---

## Uninstall / Revert to Built-In `omarchy.agents`

If installed via **Option 1** or **Option 3**:

```bash
omarchy plugin remove sush7nt.agents
omarchy plugin enable omarchy.agents
```

If installed via **Option 2** (`./install.sh`):

```bash
~/Work/omarchy-agents/install.sh --uninstall
```

---

## Requirements

- [Omarchy](https://omarchy.org/) desktop (`omarchy-shell` / Quickshell)
- `agy` CLI (Antigravity CLI, v1.5.28+ with `agy login`)
- `python3`, `jq`, and `libsecret` (`secret-tool`) — all included with Omarchy

## License

MIT
