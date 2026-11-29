#!/usr/bin/env bash
set -euo pipefail

APP_NAME="stranslate-linux"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-/usr/local}"
APP_DIR="${PREFIX}/share/${APP_NAME}"
BIN_DIR="${PREFIX}/bin"
DESKTOP_DIR="${PREFIX}/share/applications"
ICON_DIR="${PREFIX}/share/icons/hicolor/128x128/apps"

PACKAGES=(
  python3
  python3-gi
  gir1.2-gtk-3.0
  gir1.2-appindicator3-0.1
  gir1.2-keybinder-3.0
  python3-requests
  python3-xlib
  tesseract-ocr
  tesseract-ocr-chi-sim
)

if [[ "${EUID}" -eq 0 ]]; then
  SUDO=""
else
  SUDO="sudo"
fi

echo "安装 Ubuntu 20.04 依赖..."
${SUDO} apt-get update
${SUDO} apt-get install -y "${PACKAGES[@]}"

echo "安装程序文件..."
${SUDO} mkdir -p "${APP_DIR}" "${BIN_DIR}" "${DESKTOP_DIR}" "${ICON_DIR}"
for file in main.py config.py history.py hotkeys.py ocr.py screenshot.py translators.py style.css; do
  ${SUDO} install -m 0755 "${SCRIPT_DIR}/${file}" "${APP_DIR}/${file}"
done

ICON_SRC=""
for candidate in \
  "${SCRIPT_DIR}/icons/${APP_NAME}.png" \
  "${SCRIPT_DIR}/../../images/favicon.png"; do
  if [[ -f "${candidate}" ]]; then
    ICON_SRC="${candidate}"
    break
  fi
done
if [[ -n "${ICON_SRC}" ]]; then
  ${SUDO} install -m 0644 "${ICON_SRC}" "${ICON_DIR}/${APP_NAME}.png"
fi

WRAPPER="$(mktemp)"
cat > "${WRAPPER}" <<EOF
#!/usr/bin/env bash
exec /usr/bin/python3 "${APP_DIR}/main.py" "\$@"
EOF
${SUDO} install -m 0755 "${WRAPPER}" "${BIN_DIR}/${APP_NAME}"
rm -f "${WRAPPER}"

DESKTOP_FILE="$(mktemp)"
cp "${SCRIPT_DIR}/${APP_NAME}.desktop" "${DESKTOP_FILE}"
${SUDO} install -m 0644 "${DESKTOP_FILE}" "${DESKTOP_DIR}/${APP_NAME}.desktop"
rm -f "${DESKTOP_FILE}"

if command -v update-desktop-database >/dev/null 2>&1; then
  ${SUDO} update-desktop-database "${PREFIX}/share/applications" 2>/dev/null || true
fi

echo "安装完成。可从应用菜单启动 ${APP_NAME}，或运行：${APP_NAME}"
echo "注意：全局热键与截图 OCR 需要 X11 会话；Wayland 下请使用窗口内快捷键。"
