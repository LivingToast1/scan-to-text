#!/bin/bash
D=$(cd "$(dirname "$0")"; pwd); [ -f "$D/install-mac.sh" ] || D="$D/mac"
bash "$D/install-mac.sh" "$@" || echo "The installation did not finish."
read -r -p "Press Return to close." _ || true
