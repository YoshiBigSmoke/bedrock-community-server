#!/bin/bash
# mapa.sh — baja el mundo del VPS, dibuja el mapa y arma la página. Se corre DESDE TU PC.
#
#   scripts/mapa.sh               mundo del VPS → mapa → datos de la web → (pregunta) publicar en Vercel
#   scripts/mapa.sh --local       usa el mundo del server de tu PC (para probar)
#   scripts/mapa.sh --sin-bajar   vuelve a dibujar con la última copia (build/mapa/mundo)
#
# El ciclo de cada lunes, ya abierta la semana nueva:
#   1. En el VPS:  ssh mc  →  cd zenicraft  →  scripts/zeni.sh pregenerar   (genera el anillo nuevo)
#   2. En la PC:   scripts/mapa.sh                                           (lo dibuja y lo publica)
# Entre semana se puede correr solo el paso 2 para que el mapa muestre lo que han construido y saqueado.
#
# Qué hace: congela las escrituras de BDS (`save hold`), copia la carpeta del mundo, las reanuda
# (`save resume`), y se trae esa copia. Dibuja con scripts/mapa.py (venv .venv), arma los datos de
# la temporada y la guía con scripts/web.py y el recetario (recetas + íconos) con scripts/recetario.py.
# La web se publica con la CLI de Vercel.

set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ"

HOST="${ZENI_HOST:-mc}"
NIVEL="$(grep -E '^level-name=' config/server.properties | cut -d= -f2-)"
COPIA="build/mapa/mundo"
WEB="web/proyectinescraft"
modo="${1:-}"

[[ -x .venv/bin/python ]] || { err "Falta el venv (.venv con amulet-core): ver scripts/importar-build.py"; exit 1; }
mkdir -p build/mapa

if [[ "$modo" == "--local" ]]; then
  titulo "Copiando el mundo del server local"
  if docker ps --format '{{.Names}}' | grep -q '^zenicraft-survival$'; then
    bash scripts/zeni.sh comando "save hold" >/dev/null; sleep 6
    rsync -a --delete "data/survival/worlds/$NIVEL/" "$COPIA/"
    bash scripts/zeni.sh comando "save resume" >/dev/null
  else
    rsync -a --delete "data/survival/worlds/$NIVEL/" "$COPIA/"
  fi
elif [[ "$modo" != "--sin-bajar" ]]; then
  titulo "Copiando el mundo en el VPS ($HOST)"
  ssh -o ConnectTimeout=8 "$HOST" true || { err "No conecto a '$HOST' por SSH"; exit 1; }
  # Copia rápida AHÍ MISMO (disco local) mientras BDS no escribe; así el "save hold" dura segundos y no
  # lo que tarde la descarga.
  ssh "$HOST" "cd ~/zenicraft && if docker compose ps --status running 2>/dev/null | grep -q survival; then
      scripts/zeni.sh comando 'save hold' >/dev/null; sleep 6
      rsync -a --delete 'data/survival/worlds/$NIVEL/' ~/zc-mapa/
      scripts/zeni.sh comando 'save resume' >/dev/null
    else rsync -a --delete 'data/survival/worlds/$NIVEL/' ~/zc-mapa/; fi"
  ok "Copia lista en el VPS"
  titulo "Bajando la copia"
  rsync -az --delete --info=progress2 "$HOST:zc-mapa/" "$COPIA/"
fi
[[ -d "$COPIA/db" ]] || { err "No hay mundo en $COPIA"; exit 1; }
ok "Mundo en $COPIA ($(du -sh "$COPIA" | cut -f1))"

titulo "Dibujando el mapa"
.venv/bin/python scripts/mapa.py "$COPIA"

titulo "Datos de la temporada y la guía"
python3 scripts/web.py
titulo "Recetario de la guía (recetas e íconos de Minecraft y de los addons)"
.venv/bin/python scripts/recetario.py

titulo "Listo para publicar"
info "Para verla antes en tu PC:  (cd $WEB && python3 -m http.server 8000)  →  http://localhost:8000"
echo -ne "${Y}¿Publicar en Vercel (proyectinescraft.vercel.app)? [s/N] ${NC}"; read -r r
[[ "$r" == [sS] ]] || { info "No publiqué. Cuando quieras: cd $WEB && vercel deploy --prod"; exit 0; }
(cd "$WEB" && vercel deploy --prod)
ok "Publicado"
