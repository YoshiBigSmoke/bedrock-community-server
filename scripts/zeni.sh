#!/bin/bash
# zeni.sh — controla el server de ProyectinesCraft.
# Funciona igual en tu PC (pruebas) y en el VPS (producción).
#
#   scripts/zeni.sh arrancar    copia la config del repo y prende el server
#   scripts/zeni.sh reiniciar   copia la config y reinicia (patea a los jugadores)
#   scripts/zeni.sh parar       apaga guardando el mundo
#   scripts/zeni.sh logs        sigue el log en vivo (Ctrl-C para salir, el server sigue)
#   scripts/zeni.sh consola     entra a la consola del server (salir: Ctrl-P y luego Ctrl-Q)
#   scripts/zeni.sh estado      contenedores, RAM/CPU y la IP para conectarse
#   scripts/zeni.sh permitir "Gamertag"   agrega a la allow-list (luego: reiniciar)
#   scripts/zeni.sh quitar "Gamertag"     lo saca de la allow-list (luego: reiniciar)
#   scripts/zeni.sh comando "list" ["otro"...]   manda comandos a la consola sin entrar a ella
#   scripts/zeni.sh colocar-hub           pone el spawn japonés en el cielo (ver config/hub.conf)
#   scripts/zeni.sh construir             construye los plugins (plugins/*) como .whl en build/
#                                         y el resource pack (texturas + canciones de la rocola)
#   scripts/zeni.sh temporada             en qué semana vamos, qué está abierto y los eventos (config/temporada.toml)
#   scripts/zeni.sh pregenerar [--plan]   genera el terreno hasta el borde de la semana (para el mapa de la web)
#   scripts/zeni.sh amigos                (VPS) prende MCXboxBroadcast: el server sale en la pestaña Amigos de las consolas

source "$(dirname "$0")/lib.sh"
cd "$RAIZ" || exit 1

DATOS="$RAIZ/data/survival"
# Archivos que mandan desde el repo: config/ es la fuente de verdad, data/ es solo el estado
CONFIG_ARCHIVOS=(server.properties allowlist.json permissions.json)

nivel() { grep -E '^level-name=' config/server.properties | cut -d= -f2-; }

# Construye cada plugin de plugins/*/ como .whl en build/plugins/.
# En la PC se usa uv; en el VPS no hay uv y se usan las wheels que subió deploy.sh.
construir_plugins() {
  if ! command -v uv >/dev/null; then
    info "Sin uv: uso las wheels que ya están en build/plugins/"
    return 0
  fi
  titulo "Construyendo plugins"
  rm -rf build/plugins && mkdir -p build/plugins
  for p in plugins/*/pyproject.toml; do
    [[ -f "$p" ]] || continue
    uv build -q --wheel -o build/plugins "$(dirname "$p")" && ok "$(dirname "$p")" || { err "Falló $(dirname "$p")"; exit 1; }
  done
}

# Arma el resource pack (packs/zenicraft_rp): las texturas de packs/zenicraft_rp_base/ + las canciones
# de la rocola (config/rocola.toml + musica/). Ver scripts/rocola.py.
# Solo en la PC (la que tiene uv, igual que los plugins): el VPS no tiene musica/ ni ffmpeg, usa el
# pack ya armado que subió deploy.sh.
construir_rocola() {
  command -v uv >/dev/null || return 0
  titulo "Resource pack (texturas + rocola)"
  python3 scripts/rocola.py | sed 's/^/    /'
  [[ ${PIPESTATUS[0]} -eq 0 ]] || { err "No armé el resource pack (mira el mensaje de arriba)"; exit 1; }
}

aplicar_config() {
  titulo "Aplicando config del repo"
  mkdir -p "$DATOS"
  for f in "${CONFIG_ARCHIVOS[@]}"; do
    if [[ -f "config/$f" ]]; then
      cp "config/$f" "$DATOS/$f"
      ok "config/$f → data/survival/$f"
    else
      warn "config/$f no existe todavía; el server usará el suyo"
    fi
  done
  # Plugins: Endstone instala con pip cada .whl que encuentre en plugins/ al arrancar
  if compgen -G "build/plugins/*.whl" >/dev/null; then
    mkdir -p "$DATOS/plugins"
    rm -f "$DATOS"/plugins/endstone_zenicraft*.whl
    cp build/plugins/*.whl "$DATOS/plugins/"
    ok "plugins: $(cd build/plugins && ls *.whl | tr '\n' ' ')"
  fi
  # Packs: los nuestros (packs/zenicraft_bp) + los addons de las semanas ya abiertas (config/temporada.toml).
  # addons.py también escribe DENTRO del mundo qué packs tiene prendidos (world_*_packs.json).
  # PIPESTATUS[0] = cómo terminó python (el `| sed` escondería el error).
  python3 scripts/addons.py instalar "$DATOS" "$DATOS/worlds/$(nivel)" | sed 's/^/    /'
  if [[ ${PIPESTATUS[0]} -ne 0 ]]; then
    err "No instalé los packs (mira el mensaje de arriba). No prendo el server."
    exit 1
  fi
}

# Coloca el hub (4 piezas .mcstructure) en el cielo y pone el spawn del mundo ahí.
colocar_hub() {
  source config/hub.conf
  local meta=packs/zenicraft_bp/structures/zenicraft/hub.json
  [[ -f "$meta" ]] || { err "No existe $meta (corre scripts/importar-build.py)"; exit 1; }
  # Tamaño total y piezas salen del .json que generó importar-build.py
  read -r SX SY SZ < <(python3 -c "import json;print(*json.load(open('$meta'))['tamano'])")
  local x1=$((HUB_X + SX - 1)) z1=$((HUB_Z + SZ - 1))

  titulo "Colocando el hub en ($HUB_X,$HUB_Y,$HUB_Z) → ($x1,$((HUB_Y + SY - 1)),$z1)"
  # Ticking area: obliga a cargar esos chunks aunque no haya nadie cerca.
  # Sin esto /structure load falla en chunks que no están cargados.
  mandar_comandos "tickingarea add $HUB_X 0 $HUB_Z $x1 0 $z1 zenihub"
  info "Esperando a que carguen los chunks..."
  sleep 8
  local cmds=()
  while read -r nombre ox oz; do
    cmds+=("structure load zenicraft:$nombre $((HUB_X + ox)) $HUB_Y $((HUB_Z + oz))")
  done < <(python3 -c "
import json
for p in json.load(open('$meta'))['piezas']: print(p['nombre'], p['offset'][0], p['offset'][2])")
  PAUSA_CMD=2 mandar_comandos "${cmds[@]}" "setworldspawn $SPAWN" "gamerule spawnradius 0" "tickingarea remove zenihub"
  log_reciente 40s | grep -iE 'structure|spawn|gamerule|ticking|error|unknown|fail' | tail -n 12
  ok "Hub colocado. Spawn del mundo: $SPAWN"
}

# Edita config/allowlist.json: $1 = agregar|quitar, $2 = gamertag.
# El JSON es una lista de objetos: [{"name": "Gamertag", "ignoresPlayerLimit": false}]
# (BDS le agrega el "xuid" solo cuando el jugador entra por primera vez)
editar_allowlist() {
  python3 - "$1" "$2" config/allowlist.json <<'EOF'
import json, sys
accion, nombre, ruta = sys.argv[1:]
try:
    lista = json.load(open(ruta))
except FileNotFoundError:
    lista = []
nombres = [j["name"].lower() for j in lista]
if accion == "agregar":
    if nombre.lower() in nombres:
        sys.exit(f"{nombre} ya estaba en la allow-list")
    lista.append({"name": nombre, "ignoresPlayerLimit": False})
else:
    if nombre.lower() not in nombres:
        sys.exit(f"{nombre} no estaba en la allow-list")
    lista = [j for j in lista if j["name"].lower() != nombre.lower()]
json.dump(lista, open(ruta, "w"), indent=2, ensure_ascii=False)
print(f"allow-list: {len(lista)} jugador(es) -> " + ", ".join(j["name"] for j in lista))
EOF
}

# Manda comandos a la consola de BDS sin entrar a ella.
# La consola solo existe vía `docker attach`, que exige una terminal (TTY). `script` crea
# una terminal falsa; le "tecleamos" cada comando + Enter (\r) y al final Ctrl-P Ctrl-Q
# (\x10\x11) para soltarla SIN apagar el server.
# --sig-proxy=false: si algo mata este proceso a la mitad (un `timeout`, Ctrl-C en la terminal), docker attach
# NO le pasa la señal a BDS. Con el default (true) el Ctrl-C le llegaba y lo apagaba (29-oct, en el local).
mandar_comandos() {
  {
    sleep 1
    for c in "$@"; do printf '%s\r' "$c"; sleep "${PAUSA_CMD:-0.6}"; done
    sleep 1
    printf '\x10\x11'
  } | timeout 120 script -qfec "docker attach --sig-proxy=false --detach-keys=ctrl-p,ctrl-q zenicraft-survival" /dev/null >/dev/null 2>&1
  return 0
}

# Log reciente sin códigos de color ni ruido
log_reciente() {
  docker compose logs --since "${1:-15s}" survival 2>&1 \
    | sed 's/\x1b\[[0-9;]*[A-Za-z]//g; s/^zenicraft-survival  | //; s/^> *//' \
    | grep -vE 'Packet limit|^\s*$'
}

# Apagado LIMPIO. Docker manda la señal de apagar al proceso 1 (el lanzador de Endstone), que no la
# atiende: a los 30 s (stop_grace_period) lo MATA sin guardar. Por eso, mientras Docker espera, se le
# escribe `stop` a la consola: BDS guarda el mundo y se cierra solo. Docker deja de reiniciarlo en
# cuanto empieza el stop (restart: unless-stopped), así que no hay carrera con el reinicio automático.
apagar_limpio() {
  [[ -z "$(docker compose ps --status running -q survival 2>/dev/null)" ]] && return 0
  local desde; desde=$(date +%s)
  mandar_comandos "stop" &
  docker compose stop survival
  wait
  if docker compose logs --since "$(( $(date +%s) - desde + 5 ))s" survival 2>&1 | grep -q "Quit correctly"; then
    ok "Mundo guardado (Quit correctly)"
  else
    warn "No salió \"Quit correctly\": Docker lo apagó a la fuerza y pudo perderse lo último"
  fi
}

# Antes de prender, con el server YA apagado:
# - Borra NUESTROS plugins ya instalados. Endstone los instala con pip al arrancar y pip NO reemplaza
#   una versión que ya tiene (29-oct: el hub cambió sin subir de 0.12.2 y siguió corriendo el viejo).
# - Espera a que se libere el puerto. Con network_mode: host, las conexiones TCP recién cerradas se
#   quedan ~60 s en TIME_WAIT y BDS no puede abrirlo ("Port [19132] may be in use": Docker lo
#   reiniciaba 9 veces seguidas hasta que se liberaba).
antes_de_prender() {
  [[ -n "$(docker compose ps --status running -q survival 2>/dev/null)" ]] && return 0
  rm -rf "$DATOS"/plugins/.local/lib/python3*/site-packages/endstone_zenicraft*
  local puerto; puerto=$(sed -n 's/^server-port=//p' config/server.properties)
  local espera=0
  while ss -Htan state time-wait "( sport = :${puerto:-19132} )" 2>/dev/null | grep -q . && (( espera < 75 )); do
    (( espera == 0 )) && info "Esperando a que se libere el puerto ${puerto:-19132} (TIME_WAIT, hasta ~60 s)..."
    sleep 3; (( espera += 3 ))
  done
}

# MCXboxBroadcast (solo en el VPS): el server sale en la pestaña Amigos de Xbox/PlayStation/Switch, sin DNS.
# Una cuenta de Microsoft publica el server como una partida suya; sus amigos en Minecraft → Jugar → Amigos le
# dan Unirse. Es una cuenta aparte, no la de nadie (ver config/broadcaster.yml); sus tokens: data/broadcaster/cache/.
# No reinicia el server: prende solo el broadcaster (--no-deps).
prender_broadcaster() {
  titulo "Pestaña Amigos para las consolas (MCXboxBroadcast)"
  # El perfil "prod" de compose es lo que lo deja prender (y que arrancar/reiniciar lo prendan solos)
  if ! grep -qE '^COMPOSE_PROFILES=.*prod' .env 2>/dev/null; then
    if grep -qE '^COMPOSE_PROFILES=' .env 2>/dev/null; then
      sed -i 's/^COMPOSE_PROFILES=.*/COMPOSE_PROFILES=prod/' .env
    else
      echo "COMPOSE_PROFILES=prod" >> .env
    fi
    ok ".env: COMPOSE_PROFILES=prod"
  fi
  # Corre como el usuario 1001 de la imagen con TU grupo (ver compose.yaml): el grupo tiene que poder escribir
  mkdir -p data/broadcaster
  chmod 770 data/broadcaster
  chmod -R g+rwX data/broadcaster 2>/dev/null || true
  # La config sale del repo (config/broadcaster.yml), como la del server, y se pone ANTES de prenderlo: la que
  # trae por defecto borra de amigos a los que no entren en 15 días.
  # rm antes de cp: si ya lo creó el broadcaster es del usuario 1001 y no se puede sobrescribir (sí borrar)
  rm -f data/broadcaster/config.yml
  cp config/broadcaster.yml data/broadcaster/config.yml && chmod 664 data/broadcaster/config.yml
  ok "config/broadcaster.yml → data/broadcaster/config.yml"
  docker compose stop broadcaster >/dev/null 2>&1 || true
  COMPOSE_PROFILES=prod docker compose up -d --no-deps broadcaster || { err "No prendió el broadcaster"; return 1; }
  ok "Broadcaster prendido (el server sigue igual, nadie se desconectó)"
  if [[ -s data/broadcaster/cache/cache.json ]]; then
    info "Ya tenía sesión iniciada. Lo que dice:"
  else
    warn "PRIMERA VEZ: abajo sale un link y un código. Ábrelo en tu cel o PC, pon el código y entra con la cuenta"
    warn "que va a publicar el server. Cuando diga \"Creation of Xbox LIVE session was successful!\", ya quedó."
  fi
  info "Mirando su log (Ctrl-C para dejar de mirar; el broadcaster sigue prendido)..."
  docker compose logs -f --tail 40 broadcaster
}

# Después de prender o reiniciar el server: el broadcaster se queda con la sesión de cuando el server estaba
# apagado ("Failed to ping server" / "127.0.0.1:19132 could not be resolved") y a los amigos NUEVOS del bot ya
# no les salía en la pestaña Amigos (29-oct, tras el reinicio de las 23:27; se arregló reiniciándolo). Así que,
# en cuanto el server contesta su signaling, se reinicia el broadcaster. Solo donde corre (el VPS); el server ni
# se entera (reiniciar el broadcaster sí se puede a secas: no tiene mundo que guardar).
refrescar_broadcaster() {
  [[ -n "$(docker compose ps --status running -q broadcaster 2>/dev/null)" ]] || return 0
  local puerto; puerto=$(sed -n 's/^server-port=//p' config/server.properties)
  info "Esperando a que el server conteste para refrescar la pestaña Amigos..."
  local i
  for i in $(seq 1 60); do
    if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${puerto:-19132}/v1/join', timeout=3)" 2>/dev/null; then
      docker compose restart broadcaster >/dev/null && ok "Pestaña Amigos refrescada (broadcaster reiniciado)"
      return 0
    fi
    sleep 5
  done
  warn "El server no contestó en 5 min. Cuando ya deje entrar: docker compose restart broadcaster"
}

ip_conexion() {
  # IP de la interfaz que sale a internet: en la PC es la de tu WiFi, en el VPS la pública
  ip -4 route get 1.1.1.1 | awk '{for (i = 1; i <= NF; i++) if ($i == "src") print $(i + 1)}'
}

case "${1:-}" in
  arrancar)
    construir_plugins
    construir_rocola
    aplicar_config
    titulo "Prendiendo ProyectinesCraft"
    antes_de_prender
    docker compose up -d && ok "Listo. Mira cómo arranca con: scripts/zeni.sh logs"
    refrescar_broadcaster
    ;;
  reiniciar)
    construir_plugins
    construir_rocola
    aplicar_config
    titulo "Reiniciando ProyectinesCraft"
    # Apagar limpio y luego `up`: si cambió compose.yaml (otra imagen), el contenedor se recrea ya apagado
    apagar_limpio
    antes_de_prender
    docker compose up -d && ok "Reiniciado"
    refrescar_broadcaster
    ;;
  parar)
    titulo "Apagando ProyectinesCraft (guardando el mundo)"
    apagar_limpio
    docker compose stop && ok "Apagado"
    ;;
  logs)
    docker compose logs -f --tail=100 survival
    ;;
  consola)
    warn "Para SALIR sin apagar el server: Ctrl-P y luego Ctrl-Q"
    warn "NO uses Ctrl-C aquí: eso APAGA el server"
    info "Prueba escribir: list   (jugadores conectados)"
    docker attach --detach-keys="ctrl-p,ctrl-q" zenicraft-survival
    ;;
  estado)
    titulo "Contenedores"
    docker compose ps
    titulo "Recursos"
    docker stats --no-stream $(docker compose ps -q)
    titulo "Para conectarse"
    info "Servidor: $(ip_conexion)   Puerto: 19132"
    ;;
  comando)
    shift
    [[ $# -eq 0 ]] && { err "Uso: scripts/zeni.sh comando \"list\" [\"otro comando\"...]"; exit 1; }
    mandar_comandos "$@"
    log_reciente 10s | tail -n 20
    ;;
  colocar-hub)
    colocar_hub
    ;;
  construir)
    construir_plugins
    construir_rocola
    ;;
  temporada)
    python3 scripts/temporada.py
    ;;
  pregenerar)
    shift
    python3 scripts/pregenerar.py "$@"
    ;;
  amigos)
    prender_broadcaster
    ;;
  permitir|quitar)
    [[ -z "${2:-}" ]] && { err "Falta el gamertag: scripts/zeni.sh $1 \"Gamertag\""; exit 1; }
    accion=agregar; [[ "$1" == quitar ]] && accion=quitar
    if editar_allowlist "$accion" "$2"; then
      ok "config/allowlist.json actualizado"
      info "Para que el server lo lea: scripts/zeni.sh reiniciar"
    else
      exit 1
    fi
    ;;
  *)
    sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
