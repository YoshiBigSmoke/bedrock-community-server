#!/bin/bash
# permitir-vps.sh — deja entrar a un jugador al server del VPS SIN reiniciar. Corre en tu PC.
#
#   scripts/permitir-vps.sh "Gamertag"
#
# 1) Lo anota en config/allowlist.json (si no estaba): arrancar/reiniciar copian config/ encima de data/,
#    y sin esto se perdería en el próximo reinicio.
# 2) Entra al VPS y le manda `allowlist add` a la consola del server.
#
# No usa `zeni.sh comando`: ese termina soltando la consola (Ctrl-P Ctrl-Q) y cerrándole la entrada, y el
# 2-nov eso coincidió con un apagado del server justo después de un `tp`. Aquí se manda el comando y la
# conexión se CORTA con `timeout` antes de que la consola reciba el fin de entrada (cortarla es seguro
# desde el --sig-proxy=false del 29-oct: docker attach no le pasa la señal a BDS).

set -uo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ" || exit 1

nombre="${1:-}"
[[ -z "$nombre" ]] && { err "Uso: scripts/permitir-vps.sh \"Gamertag\""; exit 1; }

titulo "Allow-list: $nombre"
if scripts/zeni.sh permitir "$nombre" >/dev/null 2>&1; then
  ok "config/allowlist.json: agregado (falta commit)"
else
  info "config/allowlist.json: ya estaba"
fi

info "Entrando al VPS (te pide la contraseña de tu llave)..."
# El nombre viaja como argumento de `bash -s` ya escapado (%q): los gamertags pueden traer espacios
ssh mc "bash -s -- $(printf '%q' "$nombre")" <<'EOF'
cd ~/zenicraft || exit 1
{ sleep 1; printf 'allowlist add "%s"\r' "$1"; sleep 6; } \
  | timeout 4 script -qfec "docker attach --sig-proxy=false zenicraft-survival" /dev/null >/dev/null 2>&1
echo "--- lo que dijo el server:"
docker compose logs --since 15s survival </dev/null 2>&1 \
  | sed 's/\x1b\[[0-9;]*[A-Za-z]//g; s/^zenicraft-survival  | //' | grep -v '^\s*$' | tail -n 6
EOF
ok "Si arriba dice que lo agregó a la allowlist, ya puede entrar."
