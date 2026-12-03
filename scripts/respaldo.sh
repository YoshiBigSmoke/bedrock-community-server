#!/bin/bash
# respaldo.sh — respaldo CONSISTENTE del mundo + los datos. Corre EN EL VPS (lo dispara el timer).
#
#   scripts/respaldo.sh        hace un respaldo y conserva los últimos 7
#
# Qué respalda: toda la carpeta data/ (mundo, economía.db, misiones.db, inventarios, saldos,
# la semana, tokens). Para que el mundo salga íntegro (no a media escritura) le pedimos a BDS
# `save hold` (guarda y congela escrituras), copiamos, y luego `save resume`.
# Las bases SQLite se "checkpointean" antes (vuelcan su WAL al archivo principal) para que el
# respaldo de cada .db sea auto-contenido.

set -uo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ"

DIR_RESP="$RAIZ/respaldos"
CONSERVAR=7
mkdir -p "$DIR_RESP"
STAMP=$(date +%Y-%m-%d_%H%M)
ARCHIVO="$DIR_RESP/data-$STAMP.tar.gz"

if [[ ! -d data ]]; then
  err "No hay carpeta data/ aquí; ¿estás en el VPS?"; exit 1
fi

titulo "Respaldo $STAMP"

# 1) Volcar el WAL de cada base a su .db (así cada base queda completa en el respaldo)
for db in data/survival/plugins/*/*.db; do
  [[ -f "$db" ]] || continue
  python3 -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('PRAGMA wal_checkpoint(TRUNCATE)'); c.close()" "$db" 2>/dev/null \
    && info "checkpoint $(basename "$db")"
done

# 2) Pedirle a BDS que guarde y congele escrituras (si el server está arriba)
if docker compose ps --status running 2>/dev/null | grep -q survival; then
  bash scripts/zeni.sh comando "save hold" >/dev/null 2>&1
  sleep 6   # le damos tiempo a volcar el mundo a disco
  RESUMIR=1
else
  warn "El server no está corriendo; respaldo en frío (igual sirve)"
  RESUMIR=0
fi

# 3) Empaquetar data/
if tar -czf "$ARCHIVO" -C "$RAIZ" data; then
  ok "Creado: $ARCHIVO ($(du -h "$ARCHIVO" | cut -f1))"
else
  err "Falló el tar; borro el parcial"; rm -f "$ARCHIVO"
fi

# 4) Reanudar escrituras
[[ "$RESUMIR" == 1 ]] && bash scripts/zeni.sh comando "save resume" >/dev/null 2>&1

# 5) Conservar solo los últimos N
sobran=$(ls -1t "$DIR_RESP"/data-*.tar.gz 2>/dev/null | tail -n +$((CONSERVAR + 1)))
if [[ -n "$sobran" ]]; then
  echo "$sobran" | xargs -r rm -f
  info "Borrados los respaldos más viejos (se conservan $CONSERVAR)"
fi

ok "Listo. Respaldos actuales:"
ls -1t "$DIR_RESP"/data-*.tar.gz 2>/dev/null | head -n "$CONSERVAR" | sed 's|.*/|    |'
