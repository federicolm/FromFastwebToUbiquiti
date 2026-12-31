#!/bin/bash
set -euo pipefail

PROJECT_NAME="FromFastwebToUbiquiti"
SERVICE_NAME="fromfastwebtoubiquiti.service"
INSTALL_DIR="/data/fromfastwebtoubiquiti"
SYSTEMD_UNIT="/etc/systemd/system/${SERVICE_NAME}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_SOURCE="${SCRIPT_DIR}/fromfastwebtoubiquiti.py"
SERVICE_SOURCE="${SCRIPT_DIR}/${SERVICE_NAME}"
EXAMPLE_CONFIG_SOURCE="${SCRIPT_DIR}/config.example.ini"
DEST_PYTHON="${INSTALL_DIR}/fromfastwebtoubiquiti.py"
DEST_CONFIG="${INSTALL_DIR}/config.ini"

usage() {
    cat <<EOF
Usage: sudo ./install.sh [CONFIG_FILE]

Installs only the runtime files required by ${PROJECT_NAME}:
  ${DEST_PYTHON}
  ${DEST_CONFIG}
  ${SYSTEMD_UNIT}

CONFIG_FILE is optional.

Without CONFIG_FILE:
  - an existing ${DEST_CONFIG} is preserved;
  - otherwise ./config.ini is used if present next to install.sh;
  - otherwise config.example.ini is copied as ${DEST_CONFIG}.

The installer does NOT enable or start the service automatically.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    usage
    exit 0
fi

if [[ $# -gt 1 ]]; then
    usage >&2
    exit 2
fi

if [[ "${EUID}" -ne 0 ]]; then
    echo "ERROR: run this installer as root (or with sudo)." >&2
    exit 1
fi

for required in "$PYTHON_SOURCE" "$SERVICE_SOURCE" "$EXAMPLE_CONFIG_SOURCE"; do
    if [[ ! -f "$required" ]]; then
        echo "ERROR: required repository file not found: $required" >&2
        exit 1
    fi
done

CONFIG_SOURCE=""
CONFIG_MODE="preserve"

if [[ $# -eq 1 ]]; then
    CONFIG_SOURCE="$(readlink -f -- "$1")"
    CONFIG_MODE="explicit"
    if [[ ! -f "$CONFIG_SOURCE" ]]; then
        echo "ERROR: configuration file not found: $1" >&2
        exit 1
    fi
elif [[ -f "$DEST_CONFIG" ]]; then
    CONFIG_MODE="preserve"
elif [[ -f "${SCRIPT_DIR}/config.ini" ]]; then
    CONFIG_SOURCE="${SCRIPT_DIR}/config.ini"
    CONFIG_MODE="repo-config"
else
    CONFIG_SOURCE="$EXAMPLE_CONFIG_SOURCE"
    CONFIG_MODE="example"
fi

echo "==> Installing ${PROJECT_NAME}"
mkdir -p "$INSTALL_DIR"

cp -f -- "$PYTHON_SOURCE" "$DEST_PYTHON"
chmod 0755 "$DEST_PYTHON"

case "$CONFIG_MODE" in
    preserve)
        echo "==> Preserving existing configuration: $DEST_CONFIG"
        ;;
    explicit|repo-config|example)
        cp -f -- "$CONFIG_SOURCE" "$DEST_CONFIG"
        chmod 0600 "$DEST_CONFIG"
        echo "==> Installed configuration from: $CONFIG_SOURCE"
        ;;
esac

# Tighten permissions also when an existing config was preserved.
if [[ -f "$DEST_CONFIG" ]]; then
    chmod 0600 "$DEST_CONFIG"
fi

cp -f -- "$SERVICE_SOURCE" "$SYSTEMD_UNIT"
chmod 0644 "$SYSTEMD_UNIT"

systemctl daemon-reload

echo
echo "Installation complete."
echo
echo "Installed files:"
echo "  $DEST_PYTHON"
echo "  $DEST_CONFIG"
echo "  $SYSTEMD_UNIT"

if [[ "$CONFIG_MODE" == "example" ]]; then
    echo
echo "IMPORTANT: config.example.ini was installed as config.ini."
    echo "Edit $DEST_CONFIG with values captured from your own Fastweb CPE before starting the service."
fi

echo
echo "Validate the configuration:"
echo "  python3 $DEST_PYTHON --config $DEST_CONFIG --check-config"
echo
echo "Then enable and start the service when ready:"
echo "  systemctl enable --now $SERVICE_NAME"
echo
echo "Live logs:"
echo "  journalctl -fu $SERVICE_NAME"
