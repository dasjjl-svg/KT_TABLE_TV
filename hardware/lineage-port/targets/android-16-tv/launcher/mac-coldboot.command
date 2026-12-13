#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
echo "======================================================================"
echo " CT1105-SB LineageOS 23.2 (Android 16 TV) Mac mini UART0 콜드부트 런처"
echo " 경로: $HERE"
echo "======================================================================"
exec /usr/bin/python3 -u "$HERE/uart_usb_coldboot.py" "$@"
