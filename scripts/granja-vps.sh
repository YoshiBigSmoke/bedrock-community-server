#!/bin/bash
# granja-vps.sh — pone una granja (los planos probados de packs/zenicraft_bp/structures/taller/) enfrente de
# ti en el server del VPS. Corre en tu PC.
#
#   scripts/granja-vps.sh                       # qué granjas hay (config/taller.toml)
#   scripts/granja-vps.sh kelp_a                # enfrente de ti, hacia donde miras
#   scripts/granja-vps.sh hierro_b norte        # hacia el norte de ti (sur, este, oeste)
#   scripts/granja-vps.sh oro_a en -78 66 947   # con su esquina de abajo (x y z menores) ahí, estés donde estés
#   scripts/granja-vps.sh prueba oro_a          # dónde quedaría y si cabe, SIN ponerla
#   scripts/granja-vps.sh redstone kelp_a -142 63 972   # solo volver a poner la redstone de una ya puesta
#   scripts/granja-vps.sh --local kelp_a        # en el server de tu PC
#
# Tienes que estar conectado, en el survival y parado (sin agacharte): la base queda a la altura de tus pies,
# a 2 bloques de ti y centrada. LO QUE HAYA EN ESE ESPACIO SE REEMPLAZA. No se arma fuera del borde ni encima
# del spawn. Tarda lo que diga `segundos` (capa por capa) + ~30 s de redstone: no te alejes hasta "Granja lista".
# Todo lo hace scripts/granja.py, que viaja por ssh en cada llamada (no hace falta deploy para usarlo).
# "Tú" es el gamertag de ZENI_YO: ZENI_YO="Gamertag" scripts/granja-vps.sh ...

set -uo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ" || exit 1

HOST="${ZENI_HOST:-mc}"
en_local=false
args=()
for a in "$@"; do
  case "$a" in
    --local) en_local=true ;;
    -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) args+=("$a") ;;
  esac
done

if $en_local; then
  python3 scripts/granja.py "${args[@]}"
else
  info "Entrando al VPS (te pide la contraseña de tu llave)..."
  # El script viaja por la entrada estándar: siempre corre la versión de tu PC
  citados=""; (( ${#args[@]} )) && citados=$(printf '%q ' "${args[@]}")
  ssh "$HOST" "cd ~/zenicraft && ZENI_YO=$(printf '%q' "${ZENI_YO:-Player1}") python3 - $citados" \
    < scripts/granja.py
fi
