#!/bin/bash
# bajar-respaldo.sh — baja los respaldos del VPS a la PC. Corre DESDE TU PC.
#
#   scripts/bajar-respaldo.sh
#
# Un respaldo que vive SOLO en el mismo server no cuenta: si el VPS muere, se va con él.
# Esto trae una copia a ~/proyectos/minecraft-server/respaldos/ (que no va en git).
# Córrelo de vez en cuando (o cuando quieras una copia fresca).

set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ"

HOST="${ZENI_HOST:-mc}"
mkdir -p respaldos

titulo "Bajando respaldos del VPS ($HOST)"
rsync -az --info=progress2 "$HOST:zenicraft/respaldos/" respaldos/
ok "Copia local en respaldos/:"
ls -1t respaldos/data-*.tar.gz 2>/dev/null | head -7 | sed 's|.*/|    |'
