#!/bin/bash
# LeafTrait installer for macOS: double-click this file (first time: right-click > Open).
# Installs everything into a ".venv" folder next to this file and puts a LeafTrait icon on the desktop.
cd "$(dirname "$0")" || exit 1
fail() { echo; echo "Installation did not finish. See the messages above."; read -r -p "Press Enter to close. "; exit 1; }
echo; echo "Installing LeafTrait in $(pwd)"; echo
xattr -dr com.apple.quarantine . 2>/dev/null   # files from a downloaded zip are otherwise blocked

# 1. Find Python 3.12 or 3.11 (needed for label reading)
PY=""
for v in 3.12 3.11; do
  for c in "python$v" "/opt/homebrew/bin/python$v" "/usr/local/bin/python$v" \
           "/Library/Frameworks/Python.framework/Versions/$v/bin/python$v"; do
    if command -v "$c" >/dev/null 2>&1; then PY="$(command -v "$c")"; break 2; fi
  done
done
if [ -z "$PY" ] && command -v brew >/dev/null 2>&1; then
  echo "Python 3.12 not found; installing it with Homebrew ..."
  brew install python@3.12 && PY="$(brew --prefix)/bin/python3.12"
fi
if [ -z "$PY" ]; then
  echo "Python 3.12 is needed. The download page opens now:"
  echo "install the 'macOS 64-bit universal2 installer' of Python 3.12, then double-click this file again."
  open "https://www.python.org/downloads/macos/"
  fail
fi
echo "Using $PY"

# 2. Private environment with all dependencies
"$PY" -m venv .venv || fail
.venv/bin/python -m pip install --upgrade pip || fail
.venv/bin/python -m pip install ".[ocr]" || fail

# 3. Launcher next to this file, and a link to it on the desktop
cat > LeafTrait.command <<'EOF'
#!/bin/bash
cd "$(dirname "$(readlink "$0" || echo "$0")")" 2>/dev/null || cd "$(dirname "$0")"
echo "Starting LeafTrait. Your browser opens in a moment; close this window to stop LeafTrait."
exec .venv/bin/leaftrait-app
EOF
chmod +x LeafTrait.command
[ -z "$LEAFTRAIT_NO_SHORTCUT" ] && ln -sf "$(pwd)/LeafTrait.command" "$HOME/Desktop/LeafTrait.command"

echo; echo "Done. Start LeafTrait with LeafTrait.command on your desktop (or in this folder)."; echo
read -r -p "Press Enter to close. "
