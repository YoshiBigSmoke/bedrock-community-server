#!/bin/bash
# revisar-vps.sh — ¿quedó bien el server del VPS? (después de un deploy, un reinicio o una caída). Corre en tu PC.
#
#   scripts/revisar-vps.sh
#
# Revisa: que contesta desde internet, los contenedores (y si Docker lo anduvo reiniciando), que el apagado
# anterior guardó el mundo, los 5 plugins, errores en el log desde que prendió, el parche de las vetas de
# Capytator (máx. 8 bloques) y que el broadcaster se refrescó DESPUÉS del server (si no, las consolas no lo ven).
# Solo lee: no reinicia nada ni le manda comandos a la consola.

set -uo pipefail
source "$(dirname "$0")/lib.sh"
cd "$RAIZ" || exit 1

HOST="${ZENI_HOST:-mc}"

titulo "Desde internet (lo mismo que pregunta Minecraft al entrar)"
ip=$(ssh -G "$HOST" 2>/dev/null | awk '$1 == "hostname" {print $2}')
if r=$(curl -s -m 6 "http://$ip:19132/v1/join") && [[ -n "$r" ]]; then
  ok "$(python3 -c 'import json,sys; print("Contesta: {name} {version}, {players}/{maxPlayers} jugando".format(**json.loads(sys.argv[1])))' "$r")"
else
  err "No contesta en $ip:19132: el server está apagado, prendiendo o trabado"
fi

info "Entrando al VPS (te pide la contraseña de tu llave)..."
ssh "$HOST" 'bash -s' <<'EOF'
cd ~/zenicraft || exit 1
source scripts/lib.sh
limpio() { sed 's/\x1b\[[0-9;]*[A-Za-z]//g; s/^zenicraft-[a-z]* *| //; s/^> *//'; }

titulo "Contenedores"
for c in zenicraft-survival zenicraft-broadcaster; do
  if ! estado=$(docker inspect -f '{{.State.Status}} {{if .State.Health}}({{.State.Health.Status}}) {{end}}· prendió {{.State.StartedAt}} · reinicios de Docker: {{.RestartCount}}' "$c" 2>/dev/null); then
    err "$c no existe"; continue
  fi
  if [[ "$estado" == running* ]]; then ok "$c: $estado"; else err "$c: $estado"; fi
done
# Hora de arranque en UTC con su "Z": sin ella, docker logs --since/--until la toma como hora LOCAL
inicio=$(docker inspect -f '{{.State.StartedAt}}' zenicraft-survival 2>/dev/null) && inicio="${inicio%%.*}Z" || inicio=""
[[ -z "$inicio" ]] && { err "Sin contenedor del server: no reviso más"; exit 1; }

titulo "Apagado anterior"
antes=$(docker compose logs --until "$inicio" --tail 60 survival 2>&1 | limpio | grep -v '^\s*$')
if [[ -z "$antes" ]]; then
  info "No hay log de antes (el contenedor es nuevo): no se puede ver cómo se apagó"
elif grep -q "Quit correctly" <<<"$antes"; then
  ok "El mundo se guardó al apagar (Quit correctly)"
else
  warn "No veo \"Quit correctly\" antes de que prendiera: ¿lo mató Docker sin guardar? Últimas líneas:"
  tail -n 5 <<<"$antes"
fi

log=$(docker compose logs --since "$inicio" survival 2>&1 | limpio)

titulo "Plugins"
for p in hub economia temporada rol minijuegos; do
  if v=$(grep -o "Enabling zenicraft_$p v[0-9.]*" <<<"$log" | tail -n 1) && [[ -n "$v" ]]; then
    ok "${v#Enabling }"
  else
    err "zenicraft_$p no cargó"
  fi
done

titulo "Errores en el log desde que prendió"
# Solo los graves. Los "ERROR" de BDS son casi todos la respuesta de comandos que mandan los plugins al
# prender ("already exists", "0 blocks filled", "No targets matched selector"...) y no significan nada.
errores=$(grep -E "Traceback|Exception|FALLA|was not found and was ignored|\[Scripting\].*(rror|xception)|ERROR\]: \[Zeni|Segmentation|SIGSEGV|Crash" <<<"$log")
if [[ -z "$errores" ]]; then
  ok "Ninguno"
else
  warn "$(wc -l <<<"$errores") línea(s); las últimas:"
  tail -n 15 <<<"$errores"
fi

titulo "Vetas de Capytator (parche: máximo 8 bloques)"
f=$(ls data/survival/behavior_packs/zc_capytator_bp_*/scripts/veinminer.js 2>/dev/null | head -n 1)
if [[ -z "$f" ]]; then
  warn "Capytator no está instalado en el server"
elif grep -q "máximo 8 bloques" "$f"; then
  ok "Instalado. Si lo apagaste en /capy:opmenu, vuelve a prender \"Minero de Vetas\""
else
  err "El server tiene la versión SIN parche (256 bloques)"
fi

titulo "Broadcaster (pestaña Amigos de las consolas)"
binicio=$(docker inspect -f '{{.State.StartedAt}}' zenicraft-broadcaster 2>/dev/null) && binicio="${binicio%%.*}Z" || binicio=""
if [[ -z "$binicio" ]]; then
  warn "No está corriendo"
else
  if [[ "$binicio" > "$inicio" ]]; then
    ok "Se reinició después del server"
  else
    err "Es de ANTES del server: las consolas pueden no verlo → ssh mc 'cd ~/zenicraft && docker compose restart broadcaster'"
  fi
  blog=$(docker compose logs --since "$binicio" broadcaster 2>&1 | limpio)
  if grep -q "Creation of Xbox LIVE session was successful" <<<"$blog"; then
    ok "Sesión de Xbox creada"
  else
    warn "No veo \"Creation of Xbox LIVE session was successful\". Lo último que dijo:"
    tail -n 5 <<<"$blog"
  fi
fi

titulo "Temporada"
info "Semana máxima abierta (zc_semana_max): $(cat data/survival/zc_semana_max 2>/dev/null || echo '?') · ZC_SEMANA en .env: $(sed -n 's/^ZC_SEMANA=//p' .env 2>/dev/null || true)"
EOF
