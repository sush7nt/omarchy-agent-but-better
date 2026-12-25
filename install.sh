#!/bin/bash
# Install (symlink) or uninstall the local sush7nt.agents Omarchy shell plugin.
# Usage:
#   ./install.sh              Install symlink & swap with omarchy.agents on bar
#   ./install.sh --uninstall  Remove symlink & restore built-in omarchy.agents

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ID="sush7nt.agents"
PLUGINS_DIR="$HOME/.config/omarchy/plugins"
TARGET_LINK="$PLUGINS_DIR/$PLUGIN_ID"

if [[ ${1:-} == "--uninstall" ]]; then
  if [[ -L $TARGET_LINK ]]; then
    rm -f "$TARGET_LINK"
    echo "Removed symlink $TARGET_LINK"
  elif [[ -e $TARGET_LINK ]]; then
    echo "Refusing to remove non-symlink $TARGET_LINK; remove manually if intended." >&2
    exit 1
  fi
  omarchy-shell shell rescanPlugins >/dev/null 2>&1 || true
  omarchy plugin enable omarchy.agents >/dev/null 2>&1 || true
  echo "Restored built-in omarchy.agents"
  exit 0
fi

mkdir -p "$PLUGINS_DIR"
if [[ -L $TARGET_LINK ]]; then
  current=$(readlink -f "$TARGET_LINK" || true)
  if [[ $current != "$REPO_DIR" ]]; then
    ln -sfn "$REPO_DIR" "$TARGET_LINK"
  fi
elif [[ -e $TARGET_LINK ]]; then
  echo "Error: $TARGET_LINK already exists and is not a symlink." >&2
  exit 1
else
  ln -s "$REPO_DIR" "$TARGET_LINK"
fi

echo "Linked $TARGET_LINK -> $REPO_DIR"

omarchy plugin validate "$REPO_DIR"
omarchy-shell shell rescanPlugins >/dev/null

discovered=0
for (( attempt = 0; attempt < 40; attempt++ )); do
  if omarchy plugin list --json | jq -e --arg id "$PLUGIN_ID" 'any(.[]; .id == $id)' >/dev/null 2>&1; then
    discovered=1
    break
  fi
  sleep 0.1
done

if (( ! discovered )); then
  echo "Error: plugin '$PLUGIN_ID' was not discovered by omarchy-shell." >&2
  exit 1
fi

omarchy plugin enable "$PLUGIN_ID"
"$REPO_DIR/bin/usage-update" --force agy
echo "Installed and swapped $PLUGIN_ID onto the bar."
