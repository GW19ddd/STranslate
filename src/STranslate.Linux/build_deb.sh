#!/usr/bin/env bash
set -euo pipefail

APP_NAME="stranslate-linux"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="${1:-0.3.8}"
OUTPUT="${2:-${SCRIPT_DIR}/${APP_NAME}_${VERSION}_all.deb}"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "${WORK_DIR}"' EXIT

PKG_DIR="${WORK_DIR}/${APP_NAME}_${VERSION}_all"
mkdir -p "${PKG_DIR}/DEBIAN" \
  "${PKG_DIR}/usr/share/${APP_NAME}" \
  "${PKG_DIR}/usr/bin" \
  "${PKG_DIR}/usr/share/applications" \
  "${PKG_DIR}/usr/share/icons/hicolor/128x128/apps"

cat > "${PKG_DIR}/DEBIAN/control" <<EOF
Package: ${APP_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-gi, gir1.2-gtk-3.0, gir1.2-appindicator3-0.1, gir1.2-keybinder-3.0, python3-requests, python3-xlib, tesseract-ocr, tesseract-ocr-chi-sim
Maintainer: STranslate Linux <stranslate@example.com>
Description: GTK translation and OCR tool for Ubuntu 20.04
 Text translation, clipboard translation, screenshot OCR, tray icon and
 global hotkeys on X11 sessions.
EOF

for file in main.py config.py history.py hotkeys.py ocr.py screenshot.py translators.py style.css; do
  install -m 0755 "${SCRIPT_DIR}/${file}" "${PKG_DIR}/usr/share/${APP_NAME}/${file}"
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
  install -m 0644 "${ICON_SRC}" "${PKG_DIR}/usr/share/icons/hicolor/128x128/apps/${APP_NAME}.png"
fi

cat > "${PKG_DIR}/usr/bin/${APP_NAME}" <<EOF
#!/usr/bin/env bash
exec /usr/bin/python3 /usr/share/${APP_NAME}/main.py "\$@"
EOF
chmod 0755 "${PKG_DIR}/usr/bin/${APP_NAME}"
install -m 0644 "${SCRIPT_DIR}/${APP_NAME}.desktop" \
  "${PKG_DIR}/usr/share/applications/${APP_NAME}.desktop"

dpkg-deb --build "${PKG_DIR}" "${OUTPUT}"
echo "已生成 ${OUTPUT}"
