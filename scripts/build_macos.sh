#!/usr/bin/env bash
# Build standalone macOS .app bundle and distributable .dmg for Taomu Manuscript Tracker.
set -euo pipefail

VERSION="${1:-1.5.0}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

RAW_ARCH="$(uname -m)"
if [[ "$RAW_ARCH" == "arm64" || "$RAW_ARCH" == "aarch64" ]]; then
  ARCH="arm64"
elif [[ "$RAW_ARCH" == "x86_64" ]]; then
  ARCH="x64"
else
  ARCH="$RAW_ARCH"
fi

echo "==> Target: macOS ($ARCH), version v${VERSION}"

echo "==> Verifying brand icon and publisher logos..."
if [[ ! -f "$ROOT/assets/taomu.icns" ]]; then
  QT_QPA_PLATFORM=offscreen "$PYTHON_BIN" "$ROOT/scripts/generate_macos_icns.py"
fi
if [[ ! -f "$ROOT/assets/publishers/ieee_portal.png" ]]; then
  QT_QPA_PLATFORM=offscreen "$PYTHON_BIN" "$ROOT/scripts/generate_publisher_logos.py"
fi

echo "==> Running unit and UI smoke tests..."
PYTHONPATH="$ROOT/src" QT_QPA_PLATFORM=offscreen "$PYTHON_BIN" -m unittest discover -s tests -v

APP_NAME="TaomuManuscriptTracker"
APP_PATH="$ROOT/dist/${APP_NAME}.app"
rm -rf "$APP_PATH" "$ROOT/dist/${APP_NAME}"

echo "==> Building macOS .app bundle via PyInstaller..."
"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --noupx \
  --onedir \
  --windowed \
  --name "$APP_NAME" \
  --icon "$ROOT/assets/taomu.icns" \
  --osx-bundle-identifier "com.taomu.manuscripttracker" \
  --paths "$ROOT/src" \
  --add-data "$ROOT/assets:assets" \
  --collect-all "playwright" \
  --hidden-import "PyQt6.QtNetwork" \
  --exclude-module "patchright" \
  --exclude-module "tkinter" \
  --exclude-module "matplotlib" \
  --exclude-module "scipy" \
  --exclude-module "numpy" \
  --exclude-module "pandas" \
  "$ROOT/scripts/run_app.py"

PLIST="$APP_PATH/Contents/Info.plist"
if [[ -f "$PLIST" && -x "/usr/libexec/PlistBuddy" ]]; then
  echo "==> Patching Info.plist metadata..."
  /usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST" 2>/dev/null || \
    /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "$PLIST"
  /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST" 2>/dev/null || \
    /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST"
  /usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName 桃牧投稿追踪" "$PLIST" 2>/dev/null || \
    /usr/libexec/PlistBuddy -c "Add :CFBundleDisplayName string 桃牧投稿追踪" "$PLIST"
  /usr/libexec/PlistBuddy -c "Set :NSHighResolutionCapable true" "$PLIST" 2>/dev/null || \
    /usr/libexec/PlistBuddy -c "Add :NSHighResolutionCapable bool true" "$PLIST"
fi

echo "==> Applying ad-hoc code signature for Apple Silicon / Gatekeeper compatibility..."
codesign --force --deep --sign - "$APP_PATH"
codesign --verify --verbose=1 "$APP_PATH" || true

SMOKE_DIR="$(mktemp -d)"
STAGE_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "$SMOKE_DIR" "$STAGE_DIR"
}
trap cleanup EXIT

echo "==> Smoke testing frozen macOS .app..."
QT_QPA_PLATFORM=offscreen TAOMU_DATA_DIR="$SMOKE_DIR" "$APP_PATH/Contents/MacOS/${APP_NAME}" --version
QT_QPA_PLATFORM=offscreen TAOMU_DATA_DIR="$SMOKE_DIR" "$APP_PATH/Contents/MacOS/${APP_NAME}" --smoke-test

DMG_PATH="$ROOT/dist/${APP_NAME}-v${VERSION}-macos-${ARCH}.dmg"
rm -f "$DMG_PATH"

echo "==> Staging DMG contents..."
ditto "$APP_PATH" "$STAGE_DIR/${APP_NAME}.app"
ln -s /Applications "$STAGE_DIR/Applications"
cp "$ROOT/LICENSE" "$STAGE_DIR/LICENSE"
if [[ -f "$ROOT/README.md" ]]; then
  cp "$ROOT/README.md" "$STAGE_DIR/README.md"
fi

echo "==> Creating compressed DMG image: $DMG_PATH"
DMG_CREATED=0
for attempt in 1 2 3; do
  if hdiutil create \
    -volname "TaomuManuscriptTracker" \
    -srcfolder "$STAGE_DIR" \
    -ov \
    -format UDZO \
    "$DMG_PATH"; then
    DMG_CREATED=1
    break
  fi
  echo "hdiutil attempt ${attempt} failed (likely Spotlight lock), retrying in 4s..."
  rm -f "$DMG_PATH"
  sleep 4
done

if [[ "$DMG_CREATED" -ne 1 ]]; then
  echo "ERROR: Failed to create DMG after 3 attempts." >&2
  exit 1
fi

echo "==> Build completed successfully."
echo "    App Bundle: $APP_PATH"
echo "    DMG Image:  $DMG_PATH"
ls -lh "$DMG_PATH"
