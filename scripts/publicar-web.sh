#!/bin/bash
# publicar-web.sh — vuelve a armar los datos de la página y la publica en Vercel, SIN preguntar.
#
#   scripts/publicar-web.sh
#
# Para cuando algo de la página depende de la FECHA (ej. la dirección del server sale desde el día
# del estreno: config/web.toml `publicar_desde`). Lo corre un timer de la PC:
#   systemctl --user list-timers            ver cuándo toca
#   journalctl --user -u proyectinescraft-estreno   ver qué pasó
# A mano y con el mapa nuevo, mejor scripts/mapa.sh (ese sí pregunta antes de publicar).

set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ"

titulo "Datos de la página (scripts/web.py)"
python3 scripts/web.py

titulo "Publicando en Vercel"
cd web/proyectinescraft
vercel deploy --prod --yes
ok "Publicado: https://proyectinescraft.vercel.app"
