#!/usr/bin/env bash
# Install KODEX IDE for the current user only (no sudo). It adds a launcher entry and icons under ~/.local/share.
# The launcher runs the code in this folder, so edits here take effect the next time you start the app.
# Remove it again with ./uninstall.sh
set -euo pipefail

APP_ID="dev.kodex.ide"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN="$HOME/.local/bin"

[ -f "$HERE/assets/icons/hicolor/256x256/apps/$APP_ID.png" ] || { echo "Icons are missing. Run: python3 tools/make_icons.py ../kodex8.png" >&2; exit 1; }
python3 -c "import gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1')" 2>/dev/null \
  || { echo "GTK4 and libadwaita for Python are required (python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1)." >&2; exit 1; }
python3 -c "import gi; gi.require_version('Vte','3.91')" 2>/dev/null \
  || { echo "The GTK4 VTE terminal bindings are required (gir1.2-vte-3.91)." >&2; exit 1; }

mkdir -p "$DATA/applications" "$DATA/icons" "$BIN"
cp -r "$HERE/assets/icons/hicolor" "$DATA/icons/"

cat > "$DATA/applications/$APP_ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=KODEX IDE
GenericName=AI Code Editor
Comment=Local AI coding assistant that reads your project before it changes anything
Exec="$HERE/run.sh" %f
Icon=$APP_ID
Terminal=false
Categories=Development;IDE;
Keywords=code;editor;ai;kodex;
StartupNotify=true
StartupWMClass=$APP_ID
EOF
chmod 644 "$DATA/applications/$APP_ID.desktop"

# A command-line shortcut: `kodex-ide [folder]`
cat > "$BIN/kodex-ide" <<EOF
#!/usr/bin/env bash
exec "$HERE/run.sh" "\$@"
EOF
chmod 755 "$BIN/kodex-ide"

desktop-file-validate "$DATA/applications/$APP_ID.desktop" || { echo "The launcher file did not validate." >&2; exit 1; }
gtk-update-icon-cache -f -t "$DATA/icons/hicolor" >/dev/null 2>&1 || true
update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true

echo "Installed KODEX IDE."
echo "  Launcher: $DATA/applications/$APP_ID.desktop"
echo "  Command:  $BIN/kodex-ide"
echo "Open the Activities / app grid and search for \"KODEX\". If it does not show up at once, log out and in."
