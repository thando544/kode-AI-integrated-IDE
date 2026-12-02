#!/usr/bin/env bash
# Remove what ./install.sh added. Your projects and the saved session logs in data/ are not touched.
set -euo pipefail

APP_ID="dev.kodex.ide"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"

rm -f "$DATA/applications/$APP_ID.desktop" "$HOME/.local/bin/kodex-ide"
find "$DATA/icons/hicolor" -name "$APP_ID.png" -delete 2>/dev/null || true
gtk-update-icon-cache -f -t "$DATA/icons/hicolor" >/dev/null 2>&1 || true
update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
echo "Removed KODEX IDE launcher and icons."



 