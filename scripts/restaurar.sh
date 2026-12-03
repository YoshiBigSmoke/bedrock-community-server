#!/bin/bash
# restaurar.sh — restaura un respaldo. Corre EN EL VPS.
#
#   scripts/restaurar.sh                       restaura el MÁS RECIENTE
#   scripts/restaurar.sh <archivo.tar.gz>      restaura ese respaldo
#   (agrega  --si  al final para no preguntar; úsalo con cuidado)
#
# Un respaldo que nunca restauraste NO es un respaldo. Esto apaga el server, guarda la data
# actual a un lado (data-reemplazada-FECHA, por si acaso), extrae el respaldo y vuelve a prender.

set -uo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ"

SI=0
args=()
for a in "$@"; do [[ "$a" == "--si" ]] && SI=1 || args+=("$a"); done

ARCHIVO="${args[0]:-$(ls -1t "$RAIZ"/respaldos/data-*.tar.gz 2>/dev/null | head -1)}"
[[ -f "$ARCHIVO" ]] || { err "No encuentro el respaldo '${ARCHIVO:-<ninguno>}'"; exit 1; }

# Verificamos que el tar esté sano ANTES de tocar nada
tar -tzf "$ARCHIVO" >/dev/null 2>&1 || { err "El respaldo está dañado (tar ilegible). No toco nada."; exit 1; }

titulo "Restaurar $ARCHIVO"
warn "Esto REEMPLAZA el mundo y los datos actuales por los del respaldo."
if [[ "$SI" != 1 ]]; then
  echo -ne "${Y}¿Seguro? Escribe 'restaurar' para confirmar: ${NC}"; read -r r
  [[ "$r" == "restaurar" ]] || { info "Cancelado"; exit 0; }
fi

titulo "1/4 Apagando el server (guardando)"
bash scripts/zeni.sh parar   # con `stop` por la consola: `docker compose stop` solo lo mataba sin guardar

STAMP=$(date +%Y-%m-%d_%H%M%S)
titulo "2/4 Guardando la data actual a un lado"
mv data "data-reemplazada-$STAMP"
ok "La data anterior quedó en data-reemplazada-$STAMP (bórrala cuando confirmes que todo bien)"

titulo "3/4 Extrayendo el respaldo"
if tar -xzf "$ARCHIVO" -C "$RAIZ"; then
  ok "Restaurado"
else
  err "Falló la extracción. Devuelvo la data anterior."
  rm -rf data; mv "data-reemplazada-$STAMP" data
  docker compose up -d
  exit 1
fi

titulo "4/4 Prendiendo el server"
docker compose up -d
ok "Listo. Revisa que todo esté como esperabas (saldos, mundo, misiones)."
info "Si algo salió mal, la data anterior está en data-reemplazada-$STAMP"
