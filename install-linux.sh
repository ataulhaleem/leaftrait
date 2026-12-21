#!/bin/bash
# LeafTrait installer for Linux: run  bash install-linux.sh  in this folder
# (or double-click it, if your file manager runs scripts).
# Installs everything into a ".venv" folder next to this file and adds LeafTrait to the app menu.
cd "$(dirname "$0")" || exit 1
fail() { echo; echo "Installation did not finish. See the messages above."; read -r -p "Press Enter to close. "; exit 1; }
echo; echo "Installing LeafTrait in $(pwd)"; echo

# 1. Python 3.12 or 3.11 (label reading needs one of these); any Python >= 3.10 works without it
PY=""
for c in python3.12 python3.11; do command -v "$c" >/dev/null 2>&1 && { PY="$(command -v "$c")"; break; }; done
if [ -z "$PY" ] && command -v python3 >/dev/null 2>&1 && \
   python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  PY="$(command -v python3)"
  echo "Python 3.11/3.12 not found; using $($PY --version). Label reading (OCR) will not be available."
  echo "For it, install python3.12 (e.g. Ubuntu: sudo apt install python3.12 python3.12-venv) and run this again."
fi
if [ -z "$PY" ]; then
  echo "Python 3.10 or newer is needed. Install it with your package manager, for example:"
  echo "  Ubuntu/Debian:  sudo apt install python3 python3-venv"
  echo "  Fedora:         sudo dnf install python3.12"
  fail
fi
echo "Using $PY"

# 2. Private environment with all dependencies
"$PY" -m venv .venv || { echo "Ubuntu/Debian: sudo apt install python3-venv  (or python3.12-venv)"; fail; }
.venv/bin/python -m pip install --upgrade pip || fail
.venv/bin/python -m pip install ".[ocr]" || fail

# 3. Launcher next to this file, and an entry in the application menu
cat > LeafTrait.sh <<'EOF'
#!/bin/bash
cd "$(dirname "$(readlink -f "$0")")" || exit 1
exec .venv/bin/leaftrait-app
EOF
chmod +x LeafTrait.sh
if [ -z "$LEAFTRAIT_NO_SHORTCUT" ]; then
  mkdir -p "$HOME/.local/share/applications"
  cat > "$HOME/.local/share/applications/leaftrait.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=LeafTrait
Comment=Leaf area, shape and colour from scans
Exec="$(pwd)/LeafTrait.sh"
Terminal=true
Categories=Science;Education;
EOF
fi

echo; echo "Done. Start LeafTrait from your application menu, or with ./LeafTrait.sh in this folder."; echo
read -r -p "Press Enter to close. "
