#!/bin/bash
set -euo pipefail

SERVICE_NAME="fromfastwebtoubiquiti.service"
INSTALL_DIR="/data/fromfastwebtoubiquiti"
SYSTEMD_UNIT="/etc/systemd/system/${SERVICE_NAME}"

if [[ "${EUID}" -ne 0 ]]; then
    echo "ERROR: run this uninstaller as root (or with sudo)." >&2
    exit 1
fi

echo "==> Stopping and disabling ${SERVICE_NAME}"
systemctl disable --now "$SERVICE_NAME" 2>/dev/null || true

if [[ -f "$SYSTEMD_UNIT" || -L "$SYSTEMD_UNIT" ]]; then
    rm -f -- "$SYSTEMD_UNIT"
    echo "==> Removed $SYSTEMD_UNIT"
fi

if [[ -d "$INSTALL_DIR" ]]; then
    rm -rf -- "$INSTALL_DIR"
    echo "==> Removed $INSTALL_DIR"
fi

systemctl daemon-reload
systemctl reset-failed "$SERVICE_NAME" 2>/dev/null || true

echo
echo "Uninstallation complete."
echo "The service unit, Python script, configuration file and runtime data under $INSTALL_DIR have been removed."
