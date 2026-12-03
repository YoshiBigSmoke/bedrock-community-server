#!/bin/bash
# deploy.sh — sube el repo al VPS y reinicia ProyectinesCraft. Se corre DESDE TU PC.
#
#   scripts/deploy.sh            sube y reinicia (patea a los que estén jugando)
#   scripts/deploy.sh --solo-subir   sube los archivos sin reiniciar
#
# Qué viaja: compose.yaml, config/, scripts/ (y luego plugins/packs).
# Qué NO viaja: data/ (el mundo vive en el VPS), .env (es de cada máquina), .git, musica/ (las
# canciones originales: viaja el resource pack ya armado, packs/zenicraft_rp), web/ (va a Vercel con
# scripts/mapa.sh) ni build/mapa/ (la copia del mundo para dibujar el mapa).

set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ"

HOST="${ZENI_HOST:-mc}"           # alias de ~/.ssh/config
DESTINO="zenicraft"               # ~/zenicraft en el VPS

titulo "Revisando antes de subir"
if [[ -n "$(git status --porcelain)" ]]; then
  warn "Tienes cambios sin commit. La regla es: todo pasa por git."
  git status --short
  echo -ne "${Y}¿Subir de todas formas? [s/N] ${NC}"; read -r r
  [[ "$r" == [sS] ]] || { err "Cancelado"; exit 1; }
fi
ssh -o ConnectTimeout=8 "$HOST" true || { err "No conecto a '$HOST' por SSH"; exit 1; }
ok "SSH a $HOST OK"
# TODO (Fase 1): respaldo del mundo ANTES de cada deploy

titulo "Construyendo plugins (las wheels viajan en build/)"
bash scripts/zeni.sh construir

titulo "Subiendo archivos"
# --delete borra en el VPS lo que ya no exista en el repo, PERO los --exclude están
# protegidos: rsync nunca borra data/ ni .env de allá.
# La "/" del principio ancla a la raíz del repo: 'data/' sin ella también se saltaba CUALQUIER carpeta
# llamada data (hasta el 29-oct no subía scripts/data/ de Kaleidoscope Cookery y su script tronaba).
rsync -az --delete --itemize-changes \
  --exclude '.git/' --exclude '/data/' --exclude '/.env' --exclude '/respaldos/' \
  --exclude '__pycache__/' --exclude '/.venv/' --exclude '/musica/' \
  --exclude '/build/mapa/' --exclude '/web/' \
  ./ "$HOST:$DESTINO/"
ok "Archivos arriba"

if [[ "${1:-}" == "--solo-subir" ]]; then
  info "No reinicié. Cuando quieras: ssh $HOST '~/$DESTINO/scripts/zeni.sh reiniciar'"
  exit 0
fi

titulo "Reiniciando en el VPS"
warn "Esto patea a los que estén jugando."
echo -ne "${Y}¿Reiniciar ya? [s/N] ${NC}"; read -r r
[[ "$r" == [sS] ]] || { info "Subido sin reiniciar"; exit 0; }
ssh -t "$HOST" "cd ~/$DESTINO && scripts/zeni.sh reiniciar"
ok "Deploy terminado. Logs: ssh $HOST '~/$DESTINO/scripts/zeni.sh logs'"
