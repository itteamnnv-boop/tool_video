#!/usr/bin/env bash
# Đóng gói VideoAgent cho macOS (chạy TRÊN MÁY MAC hoặc GitHub Actions — PyInstaller không build chéo từ Windows):
#   1) PyInstaller → dist/VideoAgent.app
#   2) hdiutil     → dist/VideoAgent-<phiên bản>-macOS-<arm64|x86_64>.dmg (kéo app vào Applications để cài)
# Bản CHƯA KÝ Apple: lần đầu mở → chuột phải VideoAgent → Mở (hoặc Cài đặt hệ thống → Quyền riêng tư & Bảo mật → Vẫn mở).
# Dữ liệu người dùng nằm ở ~/Library/Application Support/VideoAgent — KHÔNG đóng gói.
# Tuỳ chọn: ./build_mac.sh --skip-dmg  (chỉ build dist/VideoAgent.app)
set -euo pipefail
cd "$(dirname "$0")"

# GitHub Actions: lỗi ở bước nào → đẩy 25 dòng log cuối vào annotation của job (đọc được ở trang tóm tắt lần chạy,
# không cần tải log) để biết ngay nguyên nhân. Chạy trên máy Mac thì không ảnh hưởng.
if [ -n "${GITHUB_ACTIONS:-}" ]; then
  mkdir -p build
  LOG=build/build_mac.log
  : > "$LOG"
  exec > >(tee -a "$LOG") 2>&1
  on_fail() {
    local rc=$? line=$1 cmd=$2 tail
    sleep 1  # chờ tee ghi xong
    tail=$(tail -n 25 "$LOG" | sed -e 's/%/%25/g' -e 's/\r//g' | awk '{printf "%s%%0A", $0}')
    echo "::error title=build_mac.sh lỗi ở dòng ${line} (mã ${rc})::${cmd}%0A${tail}"
  }
  trap 'on_fail $LINENO "$BASH_COMMAND"' ERR
fi

PY="${PYTHON:-python3}"
# Python của macOS (Xcode) là 3.9 — claude-agent-sdk, yt-dlp mới cần Python 3.10+ ("No matching distribution found")
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  echo "✗ Cần Python 3.10 trở lên — '$PY' là: $("$PY" --version 2>&1 || echo 'không chạy được')" >&2
  echo "  Cài:  brew install python@3.12      rồi chạy:  PYTHON=python3.12 ./build_mac.sh" >&2
  exit 1
fi
if [ ! -d .venv ]; then "$PY" -m venv .venv; fi
# shellcheck disable=SC1091
source .venv/bin/activate
if ! python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "✗ .venv đang dùng $(python --version 2>&1) (tạo từ Python cũ) — xoá rồi chạy lại:  rm -rf .venv && PYTHON=$PY ./build_mac.sh" >&2
  exit 1
fi
pip install -q --upgrade pip
# --only-binary=cryptography: không có wheel thì báo lỗi ngay, không tự biên dịch (bản tự biên dịch đụng OpenSSL khi đóng gói)
pip install -q --only-binary=cryptography -r requirements.txt pyinstaller

VERSION=$(python -c 'import re,pathlib; print(re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path("app/__init__.py").read_text()).group(1))')
ARCH=$(uname -m)
echo "VideoAgent $VERSION · macOS $ARCH"

# pythonnet / clr_loader (WebView2 của Windows) không dùng trên macOS — pywebview dùng WebKit (pyobjc)
pyinstaller --noconfirm --clean --windowed \
  --name VideoAgent \
  --icon assets/icon.ico \
  --osx-bundle-identifier vn.itnnv.videoagent \
  --python-option "X utf8" \
  --add-data "ui:ui" \
  --add-data "templates:templates" \
  --add-data "assets:assets" \
  --add-data "skills:skills" \
  --collect-all playwright \
  --collect-all edge_tts \
  --collect-all webview \
  --collect-all yt_dlp \
  --collect-all curl_cffi \
  --collect-all claude_agent_sdk \
  --collect-all mcp \
  --collect-all uvicorn \
  --hidden-import app.mcp_server --hidden-import app.api.mcpserver \
  --collect-all segno --hidden-import app.web_access --hidden-import app.web_files --hidden-import app.board_backup --hidden-import app.api.backup --hidden-import app.api.webaccess --hidden-import app.users --hidden-import app.api.users --hidden-import app.spaces --hidden-import app.ngrok_tunnel --hidden-import app.api.ngrok \
  --collect-data imageio_ffmpeg \
  --hidden-import app.setup_tools --hidden-import app.api.setup --hidden-import app.tvc_claude \
  --hidden-import app.tvc_fb --hidden-import app.tvc_ads \
  main.py

PLIST="dist/VideoAgent.app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string 12.0" "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :NSHighResolutionCapable bool true" "$PLIST" 2>/dev/null || true

# ffmpeg / driver Playwright đóng gói kèm phải chạy được
find dist/VideoAgent.app -type f \( -name "ffmpeg-*" -o -name "node" -o -name "claude" \) -exec chmod +x {} + || true
# Tự kiểm bản build: nạp mọi thư viện + claude đi kèm SDK + ffmpeg + skill — thiếu → dừng, không ra bộ cài hỏng
CHECK="$(mktemp -t videoagent_selfcheck)"
if ! dist/VideoAgent.app/Contents/MacOS/VideoAgent --selfcheck "$CHECK"; then
  cat "$CHECK" 2>/dev/null || true
  echo "✗ Tự kiểm bản build lỗi (xem các dòng FAIL ở trên)" >&2
  exit 1
fi
cat "$CHECK"
# ký ad-hoc (không cần tài khoản Apple) — macOS chip M bắt buộc mọi file chạy phải có chữ ký.
# Xoá thuộc tính mở rộng trước (com.apple.quarantine, FinderInfo…) — còn sót thì codesign báo
# "resource fork, Finder information, or similar detritus not allowed".
echo "== Ký app (ad-hoc)"
xattr -cr dist/VideoAgent.app
codesign --force --deep --sign - dist/VideoAgent.app
codesign --verify --deep --verbose=1 dist/VideoAgent.app
echo "Xong: dist/VideoAgent.app"

if [ "${1:-}" = "--skip-dmg" ]; then exit 0; fi
echo "== Tạo .dmg"
STAGE=build/dmg
rm -rf "$STAGE" && mkdir -p "$STAGE"
cp -R dist/VideoAgent.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"
DMG="dist/VideoAgent-$VERSION-macOS-$ARCH.dmg"
rm -f "$DMG"
# hdiutil trên máy ảo GitHub hay lỗi chập chờn ("Resource busy") → thử lại tối đa 5 lần
for i in 1 2 3 4 5; do
  if hdiutil create -volname "VideoAgent $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"; then break; fi
  if [ "$i" = 5 ]; then echo "hdiutil create lỗi 5 lần liền" >&2; exit 1; fi
  echo "hdiutil create lỗi (lần $i) — thử lại sau $((i * 5)) giây…"
  sleep $((i * 5))
done
echo "Xong bộ cài: $DMG"
