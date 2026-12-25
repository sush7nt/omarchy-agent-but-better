#!/usr/bin/python3
"""Multi-account registry and isolated-home manager for Antigravity (agy).

Stores display-safe account metadata in:
  ~/.local/state/omarchy/agents/accounts/agy.json

Primary account stays in the real home (OS Secret Service keyring under
service="gemini", username="antigravity-unified" / legacy "antigravity", or
~/.gemini/antigravity-cli/antigravity-oauth-token[-unified]).

Added accounts get isolated homes under:
  ~/.local/state/omarchy/agents/accounts/agy/<id>/
where agy runs with HOME=<account_home> and AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1,
keeping credentials and daemon sockets completely separate from Main while
linking non-credential dotfiles back to the real home.
"""

from __future__ import annotations

import base64
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_THRESHOLD = 95
RESERVED_IDS = {"next", "add", "agy", "gemini", "primary", "main"}
REAL_HOME = Path(os.environ.get("OMARCHY_REAL_HOME") or Path.home())


def state_root() -> Path:
  return Path(os.environ.get("XDG_STATE_HOME") or (REAL_HOME / ".local" / "state")) / "omarchy" / "agents"


def accounts_root() -> Path:
  return state_root() / "accounts"


def agy_accounts_dir() -> Path:
  return accounts_root() / "agy"


def registry_path() -> Path:
  return accounts_root() / "agy.json"


def primary_app_root() -> Path:
  return Path(os.environ.get("AGY_DIR") or (REAL_HOME / ".gemini" / "antigravity-cli"))


def read_json(path: Path) -> Any:
  try:
    return json.loads(path.read_text(encoding="utf-8"))
  except Exception:
    return None


def jwt_claims(token: Any) -> dict[str, Any]:
  if not isinstance(token, str) or "." not in token:
    return {}
  try:
    parts = token.split(".")
    if len(parts) < 2:
      return {}
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    decoded = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    return decoded if isinstance(decoded, dict) else {}
  except Exception:
    return {}


def normalize_tier_label(name: str, tier_id: str = "") -> str:
  for word in ("ultra", "pro", "plus", "free"):
    if word in tier_id.lower() or word in name.lower():
      return word.capitalize()
  if name.lower().startswith("google ai "):
    return name[10:].strip()
  return name or tier_id.replace("-tier", "").capitalize()


def find_agy_bin() -> str | None:
  path_parts = [
    os.environ.get("PATH", ""),
    f"{REAL_HOME}/.local/bin",
    f"{REAL_HOME}/.npm-global/bin",
    f"{REAL_HOME}/.local/share/mise/shims",
  ]
  filtered = []
  for part in path_parts:
    for entry in part.split(os.pathsep):
      if entry and "/omarchy/agent-accounts/bin" not in entry:
        filtered.append(entry)
  return shutil.which("agy", path=os.pathsep.join(filtered))


def keyring_lookup(username: str) -> dict[str, Any] | None:
  try:
    raw = subprocess.check_output(
      ["secret-tool", "lookup", "service", "gemini", "username", username],
      text=True,
      stderr=subprocess.DEVNULL,
      timeout=3,
    )
    data = json.loads(raw) if raw.strip() else None
    return data if isinstance(data, dict) else None
  except Exception:
    return None


def agy_status_email(home: Path | None = None) -> tuple[bool, str]:
  agy_bin = find_agy_bin()
  if not agy_bin:
    return False, ""
  env = os.environ.copy()
  if home is not None:
    env["HOME"] = str(home)
    env["AGY_CLI_FORCE_FILE_TOKEN_STORAGE"] = "1"
  try:
    proc = subprocess.run(
      [agy_bin, "login", "--status"],
      env=env,
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      timeout=8,
    )
  except Exception:
    return False, ""
  if proc.returncode != 0:
    return False, ""
  combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
  match = re.search(r"Signed in as:?\s+([^\s]+@[^\s]+?)\.?(?:\s|$)", combined, re.IGNORECASE)
  return True, (match.group(1).strip() if match else "")


def read_token_data(home: Path | None = None) -> tuple[dict[str, Any] | None, str]:
  """Return (token_dict, slot_name) checking unified slot first, then legacy."""
  if home is None:
    root = primary_app_root()
    unified_flag = (REAL_HOME / ".gemini" / "antigravity-unified-session").exists()
    order = (
      [("unified", True), ("legacy", False)]
      if unified_flag
      else [("unified", True), ("legacy", False)]
    )
    for slot, is_unified in order:
      kr_user = "antigravity-unified" if is_unified else "antigravity"
      fname = "antigravity-oauth-token-unified" if is_unified else "antigravity-oauth-token"
      data = keyring_lookup(kr_user)
      if isinstance(data, dict):
        return data, slot
      data = read_json(root / fname)
      if isinstance(data, dict):
        return data, slot
    return None, ""

  root = home / ".gemini" / "antigravity-cli"
  for slot, fname in (
    ("unified", "antigravity-oauth-token-unified"),
    ("legacy", "antigravity-oauth-token"),
  ):
    data = read_json(root / fname)
    if isinstance(data, dict):
      return data, slot
  return None, ""


def identity(home: Path | None = None) -> dict[str, Any]:
  data, slot = read_token_data(home)
  if isinstance(data, dict):
    token = data.get("token") if isinstance(data.get("token"), dict) else {}
    access = str(token.get("access_token") or data.get("access_token") or "")
    refresh = str(token.get("refresh_token") or data.get("refresh_token") or "")
    email = str(data.get("id_token_email") or "") or str(jwt_claims(data.get("id_token")).get("email") or "")
    raw_tier = str(data.get("user_tier") or "").strip()
    auth_method = str(data.get("auth_method") or "consumer")
    signed_in = bool(access or refresh)
    if not email and signed_in:
      _, status_email = agy_status_email(home)
      email = status_email
    return {
      "signedIn": signed_in,
      "email": email,
      "plan": normalize_tier_label(raw_tier) if raw_tier else "",
      "authMethod": auth_method,
      "slot": slot,
    }

  ok, status_email = agy_status_email(home)
  if ok:
    return {
      "signedIn": True,
      "email": status_email,
      "plan": "",
      "authMethod": "consumer",
      "slot": "status",
    }

  return {"signedIn": False, "email": "", "plan": "", "authMethod": "consumer", "slot": ""}


def slug(label: str) -> str:
  return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


def empty_registry() -> dict[str, Any]:
  return {
    "active": "main",
    "threshold": DEFAULT_THRESHOLD,
    "alert": "",
    "held": "",
    "accounts": [],
    "ignoredEmails": [],
    "labelOverrides": {},
  }


def primary_entry() -> dict[str, Any]:
  ident = identity(None)
  return {
    "id": "main",
    "label": "Main",
    "home": "",
    "primary": True,
    "email": ident["email"],
    "plan": ident["plan"],
  }


def normalized(data: Any) -> dict[str, Any]:
  reg = empty_registry()
  if isinstance(data, dict):
    for key in reg:
      if key in data:
        reg[key] = data[key]
  if not isinstance(reg["ignoredEmails"], list):
    reg["ignoredEmails"] = []
  reg["ignoredEmails"] = sorted({str(e).strip().lower() for e in reg["ignoredEmails"] if str(e).strip()})
  if not isinstance(reg["labelOverrides"], dict):
    reg["labelOverrides"] = {}
  accounts = [a for a in (reg["accounts"] or []) if isinstance(a, dict) and a.get("id")]
  if not any(a.get("primary") for a in accounts):
    accounts.insert(0, primary_entry())
  reg["accounts"] = accounts
  try:
    reg["threshold"] = max(50, min(100, int(reg["threshold"])))
  except Exception:
    reg["threshold"] = DEFAULT_THRESHOLD
  if not find_account(reg, str(reg["active"] or "")):
    reg["active"] = accounts[0]["id"]
  return reg


def find_account(reg: dict[str, Any], account_id: str) -> dict[str, Any] | None:
  for acc in reg["accounts"]:
    if acc.get("id") == account_id:
      return acc
  if account_id in ("primary", ":primary"):
    for acc in reg["accounts"]:
      if acc.get("primary"):
        return acc
  return None


def load_registry() -> dict[str, Any]:
  return normalized(read_json(registry_path()))


def save_registry(reg: dict[str, Any]) -> None:
  path = registry_path()
  path.parent.mkdir(parents=True, exist_ok=True)
  os.chmod(path.parent, 0o700)
  fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
  try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
      json.dump(reg, fh, indent=2)
      fh.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
  except Exception:
    Path(tmp).unlink(missing_ok=True)
    raise


class Locked:
  def __init__(self, save_on_exit: bool = True):
    self.save_on_exit = save_on_exit

  def __enter__(self) -> dict[str, Any]:
    accounts_root().mkdir(parents=True, exist_ok=True)
    os.chmod(accounts_root(), 0o700)
    self.handle = open(accounts_root() / ".agy.lock", "w")
    fcntl.flock(self.handle, fcntl.LOCK_EX)
    self.reg = load_registry()
    return self.reg

  def __exit__(self, kind, value, tb) -> None:
    try:
      if kind is None and self.save_on_exit:
        save_registry(self.reg)
    finally:
      fcntl.flock(self.handle, fcntl.LOCK_UN)
      self.handle.close()


def refresh_identities(reg: dict[str, Any]) -> None:
  for acc in reg["accounts"]:
    home = Path(acc["home"]) if acc.get("home") else None
    ident = identity(home)
    if ident["email"]:
      acc["email"] = ident["email"]
    if ident["plan"]:
      acc["plan"] = ident["plan"]


def prepare_isolated_home(home: Path, link_user_files: bool = False) -> None:
  """Create isolated HOME with private .gemini token/daemon dirs."""
  home.mkdir(parents=True, exist_ok=True)
  os.chmod(home, 0o700)
  gem_dir = home / ".gemini"
  cli_dir = gem_dir / "antigravity-cli"
  gem_dir.mkdir(parents=True, exist_ok=True)
  cli_dir.mkdir(parents=True, exist_ok=True)
  os.chmod(gem_dir, 0o700)
  os.chmod(cli_dir, 0o700)

  if not link_user_files:
    return

  # Share non-credential config/customizations from real ~/.gemini/antigravity-cli
  real_cli = primary_app_root()
  for name in ("settings.json", "mcp_config.json", "builtin", "knowledge", "mcp", "plugin_data"):
    src = real_cli / name
    dst = cli_dir / name
    if src.exists() and not dst.exists() and not dst.is_symlink():
      try:
        dst.symlink_to(src)
      except OSError:
        pass

  # Share ~/.gemini/config (global skills/AGENTS.md)
  real_gem_cfg = REAL_HOME / ".gemini" / "config"
  dst_gem_cfg = gem_dir / "config"
  if real_gem_cfg.exists() and not dst_gem_cfg.exists() and not dst_gem_cfg.is_symlink():
    try:
      dst_gem_cfg.symlink_to(real_gem_cfg)
    except OSError:
      pass

  # Share non-state parts of ~/.local without creating a cycle into ~/.local/state
  local_dir = home / ".local"
  if local_dir.is_symlink():
    local_dir.unlink()
  local_dir.mkdir(parents=True, exist_ok=True)
  for sub in ("bin", "share"):
    src = REAL_HOME / ".local" / sub
    dst = local_dir / sub
    if src.exists() and not dst.exists() and not dst.is_symlink():
      try:
        dst.symlink_to(src)
      except OSError:
        pass

  # Share every other top-level user entry (never .gemini or .local)
  try:
    for entry in REAL_HOME.iterdir():
      name = entry.name
      if name in (".gemini", ".local"):
        continue
      dst = home / name
      if not dst.exists() and not dst.is_symlink():
        try:
          dst.symlink_to(entry)
        except OSError:
          pass
  except OSError:
    pass


def unique_id(reg: dict[str, Any], label: str, email: str) -> str:
  existing = {str(a.get("id") or "") for a in reg["accounts"]}
  base = slug(label) or slug(email.split("@")[0] if "@" in email else "") or "account"
  if base in RESERVED_IDS or base in existing:
    n = 2
    while f"{base}-{n}" in existing or f"{base}-{n}" in RESERVED_IDS:
      n += 1
    return f"{base}-{n}"
  return base


def cmd_primary_signed_in() -> int:
  return 0 if identity(None)["signedIn"] else 1


def cmd_list() -> int:
  with Locked(save_on_exit=True) as reg:
    refresh_identities(reg)
    out = {
      "provider": "agy",
      "name": "Gemini",
      "active": reg["active"],
      "threshold": reg["threshold"],
      "accounts": [],
    }
    for acc in reg["accounts"]:
      home = Path(acc["home"]) if acc.get("home") else None
      ident = identity(home)
      out["accounts"].append({
        "id": acc["id"],
        "label": acc.get("label") or acc["id"],
        "home": acc.get("home") or "",
        "primary": bool(acc.get("primary")),
        "active": acc["id"] == reg["active"],
        "email": ident["email"] or acc.get("email") or "",
        "plan": ident["plan"] or acc.get("plan") or "",
        "signedIn": ident["signedIn"],
      })
  print(json.dumps(out, indent=2))
  return 0


def cmd_begin(label: str) -> int:
  pending = agy_accounts_dir() / ".pending"
  pending.mkdir(parents=True, exist_ok=True)
  os.chmod(agy_accounts_dir(), 0o700)
  os.chmod(pending, 0o700)
  home = Path(tempfile.mkdtemp(prefix="login-", dir=str(pending)))
  prepare_isolated_home(home, link_user_files=False)
  print(str(home))
  return 0


def cmd_register(label: str, pending_path: str) -> int:
  src = Path(pending_path)
  if not src.is_dir():
    print("Sign-in directory was not found.", file=sys.stderr)
    return 1

  ident = identity(src)
  if not ident["signedIn"]:
    shutil.rmtree(src, ignore_errors=True)
    print("The Gemini sign-in didn't save a credential.", file=sys.stderr)
    return 1

  email = ident["email"]
  with Locked(save_on_exit=True) as reg:
    refresh_identities(reg)
    # Check duplicate against primary
    primary = next((a for a in reg["accounts"] if a.get("primary")), None)
    if email and primary and str(primary.get("email") or "").lower() == email.lower():
      shutil.rmtree(src, ignore_errors=True)
      print(f"That's already signed in as {primary.get('label') or 'Main'} ({email}).", file=sys.stderr)
      return 1

    # If same email as an existing added account, replace its credentials in place
    existing_same = None
    if email:
      for acc in reg["accounts"]:
        if not acc.get("primary") and str(acc.get("email") or "").lower() == email.lower():
          existing_same = acc
          break

    if existing_same:
      dest = Path(existing_same["home"])
      # Copy freshly written .gemini token files into existing home
      prepare_isolated_home(dest, link_user_files=True)
      for rel in (
        Path(".gemini") / "antigravity-unified-session",
        Path(".gemini") / "antigravity-cli" / "antigravity-oauth-token-unified",
        Path(".gemini") / "antigravity-cli" / "antigravity-oauth-token",
      ):
        src_file = src / rel
        dst_file = dest / rel
        if src_file.exists():
          dst_file.parent.mkdir(parents=True, exist_ok=True)
          shutil.copy2(src_file, dst_file)
          os.chmod(dst_file, 0o600)
      shutil.rmtree(src, ignore_errors=True)
      if label.strip():
        existing_same["label"] = label.strip()
      if ident["plan"]:
        existing_same["plan"] = ident["plan"]
      existing_same["email"] = email
      acc = existing_same
    else:
      clean_label = label.strip() or (email.split("@")[0] if "@" in email else "Account")
      acc_id = unique_id(reg, clean_label, email)
      dest = agy_accounts_dir() / acc_id
      if dest.exists():
        shutil.rmtree(dest)
      shutil.move(str(src), str(dest))
      prepare_isolated_home(dest, link_user_files=True)
      acc = {
        "id": acc_id,
        "label": clean_label,
        "home": str(dest),
        "primary": False,
        "email": email,
        "plan": ident["plan"],
      }
      reg["accounts"].append(acc)

    if email and email.lower() in reg["ignoredEmails"]:
      reg["ignoredEmails"] = [e for e in reg["ignoredEmails"] if e != email.lower()]
    reg["active"] = acc["id"]

  print(json.dumps(acc))
  return 0


def cmd_homes() -> int:
  with Locked(save_on_exit=False) as reg:
    for acc in reg["accounts"]:
      active_flag = "1" if acc["id"] == reg["active"] else "0"
      primary_flag = "1" if acc.get("primary") else "0"
      home = acc.get("home") or str(REAL_HOME)
      print(f"{acc['id']}\t{home}\t{active_flag}\t{primary_flag}\t{acc.get('email') or ''}\t{acc.get('label') or acc['id']}")
  return 0


def cmd_use(target_id: str) -> int:
  with Locked(save_on_exit=True) as reg:
    refresh_identities(reg)
    prev = find_account(reg, reg["active"]) or reg["accounts"][0]
    if target_id == "next":
      ids = [a["id"] for a in reg["accounts"]]
      idx = ids.index(prev["id"]) if prev["id"] in ids else 0
      chosen = reg["accounts"][(idx + 1) % len(reg["accounts"])]
    else:
      chosen = find_account(reg, target_id)
      if not chosen:
        # Allow selecting an auto-discovered harness id by keeping it in active?
        # Prefer explicit registry accounts; if target starts with omp:/pi:/opencode:, store active id
        if target_id.startswith(("omp-", "pi-", "opencode-")):
          reg["active"] = target_id
          print(json.dumps({"previous": prev, "active": {"id": target_id, "label": target_id}, "changed": True}))
          return 0
        print(f"No Gemini account named '{target_id}'.", file=sys.stderr)
        return 1
    changed = chosen["id"] != reg["active"]
    reg["active"] = chosen["id"]
  print(json.dumps({"previous": prev, "active": chosen, "changed": changed}))
  return 0


def cmd_rename(target_id: str, new_label: str) -> int:
  clean = new_label.strip()
  if not clean:
    print("Account label cannot be empty.", file=sys.stderr)
    return 1
  with Locked(save_on_exit=True) as reg:
    acc = find_account(reg, target_id)
    if acc:
      acc["label"] = clean
      print(json.dumps(acc))
      return 0
    # Auto-discovered harness row: store override keyed by account id
    reg["labelOverrides"][target_id] = clean
    print(json.dumps({"id": target_id, "label": clean}))
    return 0


def clear_primary_sign_in() -> None:
  agy_bin = find_agy_bin()
  if agy_bin:
    try:
      subprocess.run(
        [agy_bin, "logout"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
      )
    except Exception:
      pass
  for kr_user in ("antigravity-unified", "antigravity"):
    try:
      subprocess.run(
        ["secret-tool", "clear", "service", "gemini", "username", kr_user],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=3,
      )
    except Exception:
      pass
  root = primary_app_root()
  for path in (
    root / "antigravity-oauth-token-unified",
    root / "antigravity-oauth-token",
    REAL_HOME / ".gemini" / "antigravity-unified-session",
  ):
    try:
      path.unlink(missing_ok=True)
    except OSError:
      pass


def cmd_remove(target_id: str) -> int:
  with Locked(save_on_exit=True) as reg:
    # Auto-discovered harness account (e.g. omp-...) -> hide by email without modifying omp DB
    if target_id.startswith(("omp-", "pi-", "opencode-")):
      # Resolve email from current usage record if available
      email = ""
      usage_rec = read_json(state_root() / "usage" / "agy.json") or {}
      for a in usage_rec.get("accounts") or []:
        if isinstance(a, dict) and a.get("id") == target_id:
          email = str(a.get("email") or "").strip().lower()
          label = str(a.get("label") or target_id)
          break
      else:
        label = target_id
      if email and email not in reg["ignoredEmails"]:
        reg["ignoredEmails"].append(email)
      if reg["active"] == target_id:
        reg["active"] = reg["accounts"][0]["id"]
      last = not any(identity(Path(a["home"]) if a.get("home") else None)["signedIn"] for a in reg["accounts"])
      print(json.dumps({"id": target_id, "label": label, "last": last}))
      return 0

    acc = find_account(reg, target_id or "primary")
    if not acc:
      print(f"No Gemini account named '{target_id}'.", file=sys.stderr)
      return 1

    label = str(acc.get("label") or acc["id"])
    if acc.get("primary"):
      clear_primary_sign_in()
      acc["email"] = ""
      acc["plan"] = ""
      # Check if any other added account remains signed in
      others = [a for a in reg["accounts"] if not a.get("primary")]
      if others:
        reg["active"] = others[0]["id"]
        last = False
      else:
        last = True
    else:
      home = Path(acc["home"]) if acc.get("home") else None
      if home and home.is_dir() and agy_accounts_dir() in home.parents:
        shutil.rmtree(home, ignore_errors=True)
      reg["accounts"] = [a for a in reg["accounts"] if a["id"] != acc["id"]]
      if reg["active"] == acc["id"]:
        reg["active"] = reg["accounts"][0]["id"]
      last = not any(identity(Path(a["home"]) if a.get("home") else None)["signedIn"] for a in reg["accounts"])

  print(json.dumps({"id": acc["id"], "label": label, "last": last}))
  return 0


def cmd_active_home(account_id: str = "") -> int:
  reg = load_registry()
  acc = find_account(reg, account_id or reg["active"])
  if acc and not acc.get("primary") and acc.get("home"):
    print(acc["home"])
  return 0


def main() -> int:
  args = sys.argv[1:]
  if not args:
    print("Usage: agy-accounts.py <primary-signed-in|list|begin|register|homes|use|rename|remove|active-home>", file=sys.stderr)
    return 1

  cmd = args[0]
  if cmd == "primary-signed-in":
    return cmd_primary_signed_in()
  if cmd == "list":
    return cmd_list()
  if cmd == "begin":
    return cmd_begin(args[1] if len(args) > 1 else "")
  if cmd == "register" and len(args) >= 3:
    return cmd_register(args[1], args[2])
  if cmd == "homes":
    return cmd_homes()
  if cmd == "use" and len(args) >= 2:
    return cmd_use(args[1])
  if cmd == "rename" and len(args) >= 3:
    return cmd_rename(args[1], args[2])
  if cmd == "remove":
    return cmd_remove(args[1] if len(args) > 1 else "primary")
  if cmd == "active-home":
    return cmd_active_home(args[1] if len(args) > 1 else "")

  print(f"Unknown command or missing arguments: {' '.join(args)}", file=sys.stderr)
  return 1


if __name__ == "__main__":
  raise SystemExit(main())
