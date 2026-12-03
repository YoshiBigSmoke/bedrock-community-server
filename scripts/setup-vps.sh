#!/bin/bash
# setup-vps.sh — prepara un VPS Debian 13 recién creado para ProyectinesCraft.
# Corre EN EL VPS, en dos pasos:
#
#   1) Como root (la primera vez):     bash scripts/setup-vps.sh base
#      Actualiza, crea el usuario "zeni", instala Docker, firewall, fail2ban, swap.
#
#   2) Ya entrando como zeni:          sudo bash scripts/setup-vps.sh cerrar-root
#      Prohíbe entrar como root y con contraseña. Va aparte a propósito:
#      nunca cierres una puerta antes de comprobar que la otra llave abre.
#
#   3) Respaldo diario automático:      sudo bash scripts/setup-vps.sh respaldo
#      Instala un timer de systemd que corre scripts/respaldo.sh todos los días a las 5am.
#
#   4) Cambio de semana automático:     sudo bash scripts/setup-vps.sh semana
#      Timer que reinicia el server cuando dice `cambio_de_semana` (config/temporada.toml) para
#      abrir la semana nueva, y quita ZC_SEMANA del .env (en el VPS manda la fecha).

set -euo pipefail
source "$(dirname "$0")/lib.sh"

USUARIO=zeni
DIR_APP="/home/$USUARIO/zenicraft"

[[ $EUID -eq 0 ]] || { err "Corre esto como root (o con sudo)"; exit 1; }
grep -q 'ID=debian' /etc/os-release || { err "Esto está pensado para Debian"; exit 1; }

paso_base() {
  titulo "1/8 Actualizando el sistema"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get full-upgrade -y -qq
  apt-get install -y -qq ca-certificates curl gnupg ufw fail2ban python3-systemd \
    unattended-upgrades python3 rsync
  ok "Sistema al día"

  titulo "2/8 Zona horaria → America/Mexico_City (logs y respaldos en hora de los amigos)"
  timedatectl set-timezone America/Mexico_City
  ok "$(date)"

  titulo "3/8 Swap de 2 GB (colchón por si la RAM se llena)"
  if swapon --show | grep -q .; then
    ok "Ya hay swap, no toco nada"
  else
    fallocate -l 2G /swapfile
    chmod 600 /swapfile          # solo root puede leerla: ahí cae lo que había en RAM
    mkswap -q /swapfile
    swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
    # swappiness bajo: usar la swap solo como emergencia, no como RAM normal
    echo 'vm.swappiness=10' > /etc/sysctl.d/99-zenicraft.conf
    sysctl -q -p /etc/sysctl.d/99-zenicraft.conf
    ok "Swap activa"
  fi

  titulo "4/8 Usuario $USUARIO (para no trabajar como root)"
  if id "$USUARIO" &>/dev/null; then
    ok "$USUARIO ya existe"
  else
    adduser --disabled-password --comment "ProyectinesCraft" "$USUARIO"
    ok "Usuario creado"
  fi
  # Copia la llave SSH de root: entras a zeni con la misma llave de tu PC
  install -d -m 700 -o "$USUARIO" -g "$USUARIO" "/home/$USUARIO/.ssh"
  install -m 600 -o "$USUARIO" -g "$USUARIO" /root/.ssh/authorized_keys "/home/$USUARIO/.ssh/authorized_keys"
  # sudo sin contraseña: zeni no tiene contraseña (solo llave). La seguridad está en la
  # llave SSH. Además, estar en el grupo docker ya equivale a ser root, así que esto
  # no abre nada que no estuviera abierto.
  echo "$USUARIO ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/$USUARIO
  chmod 440 /etc/sudoers.d/$USUARIO
  visudo -cq
  ok "Llave copiada y sudo listo"

  titulo "5/8 Docker (repo oficial, igual que tu otra VPS)"
  if command -v docker &>/dev/null; then
    ok "Docker ya instalado: $(docker --version)"
  else
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
      > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    ok "$(docker --version)"
  fi
  usermod -aG docker "$USUARIO"
  ok "$USUARIO en el grupo docker (OJO: eso equivale a ser root)"

  titulo "6/8 Firewall (ufw)"
  ufw --force reset >/dev/null
  ufw default deny incoming >/dev/null
  ufw default allow outgoing >/dev/null
  ufw limit 22/tcp comment 'SSH (limit = frena fuerza bruta)' >/dev/null
  # NetherNet (desde la 26.60 es lo único que hablan los clientes): el cliente pide por TCP 19132
  # a dónde conectarse (signaling, HTTP) y juega por UDP 19132 (Endstone usa un solo socket ahí).
  ufw allow 19132/tcp comment 'ProyectinesCraft signaling NetherNet' >/dev/null
  ufw allow 19132/udp comment 'ProyectinesCraft juego NetherNet (Endstone: un solo socket)' >/dev/null
  ufw --force enable >/dev/null
  ufw status verbose
  warn "El server usa network_mode: host, así que ufw SÍ manda sobre sus puertos. OJO: los puertos"
  warn "que publique Docker con ports: (otros servicios) van POR ENCIMA de ufw y quedan abiertos."

  titulo "7/8 fail2ban (banea IPs que fallan el SSH muchas veces)"
  cat > /etc/fail2ban/jail.d/zenicraft.local <<'EOF'
[sshd]
enabled = true
backend = systemd
maxretry = 5
bantime = 1h
EOF
  systemctl enable --now fail2ban >/dev/null 2>&1
  systemctl restart fail2ban
  ok "fail2ban activo"

  titulo "8/8 Actualizaciones de seguridad automáticas + carpeta de la app"
  cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
  install -d -o "$USUARIO" -g "$USUARIO" "$DIR_APP"
  # COMPOSE_PROFILES=prod prende el broadcaster (solo en el VPS)
  if [[ ! -f "$DIR_APP/.env" ]]; then
    printf 'COMPOSE_PROFILES=prod\nPUID=%s\nPGID=%s\n' "$(id -u $USUARIO)" "$(id -g $USUARIO)" > "$DIR_APP/.env"
    chown "$USUARIO:$USUARIO" "$DIR_APP/.env"
  fi
  ok "Listo: $DIR_APP"

  titulo "Paso 1 terminado"
  info "Siguiente, DESDE TU PC:"
  info "  1) ssh mc                                  (debe entrar como $USUARIO)"
  info "  2) scripts/deploy.sh --solo-subir          (sube el repo a ~/zenicraft)"
  info "  3) ssh -t mc sudo bash zenicraft/scripts/setup-vps.sh cerrar-root"
}

paso_cerrar_root() {
  titulo "Cerrando SSH: sin root y sin contraseñas"
  # El nombre empieza con 01 a propósito: en sshd la PRIMERA vez que aparece una opción
  # es la que gana, y los archivos de sshd_config.d se leen en orden alfabético.
  # Así ganamos aunque cloud-init deje un 50-cloud-init.conf con PasswordAuthentication yes.
  cat > /etc/ssh/sshd_config.d/01-zenicraft.conf <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
EOF
  sshd -t   # valida la config ANTES de aplicarla: un error aquí te dejaría fuera
  systemctl reload ssh
  ok "Aplicado. Lo que sshd ve ahora:"
  sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication) '
  warn "No cierres esta sesión hasta probar 'ssh mc' en otra terminal"
}

paso_respaldo() {
  titulo "Instalando el respaldo diario (timer de systemd, 5am hora CDMX)"
  cat > /etc/systemd/system/zenicraft-respaldo.service <<EOF
[Unit]
Description=Respaldo diario de ProyectinesCraft
After=docker.service

[Service]
Type=oneshot
User=$USUARIO
WorkingDirectory=$DIR_APP
ExecStart=/bin/bash $DIR_APP/scripts/respaldo.sh
EOF
  cat > /etc/systemd/system/zenicraft-respaldo.timer <<EOF
[Unit]
Description=Corre el respaldo de ProyectinesCraft todos los días a las 5am

[Timer]
OnCalendar=*-*-* 05:00:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now zenicraft-respaldo.timer
  ok "Timer instalado. Próximo respaldo:"
  systemctl list-timers zenicraft-respaldo.timer --no-pager | sed -n '1,2p'
  info "Para respaldar YA a mano: sudo -u $USUARIO bash $DIR_APP/scripts/respaldo.sh"
}

paso_semana() {
  # Cuándo: `cambio_de_semana` y `zona` de config/temporada.toml (ej. "lunes 05:10") → OnCalendar.
  # Así la hora vive en la temporada y no aquí. Si la cambias allá, vuelve a correr este paso.
  local cuando
  cuando=$(cd "$DIR_APP/scripts" && python3 -c '
import temporada
t = temporada.cargar_validada()["temporada"]
d, h, m = temporada.leer_cuando(t["cambio_de_semana"])
print(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d], f"*-*-* {h:02d}:{m:02d}:00", t["zona"])') \
    || { err "No pude leer cambio_de_semana de config/temporada.toml"; exit 1; }
  titulo "Instalando el cambio de semana automático (timer de systemd: $cuando)"
  # El reinicio de siempre (zeni.sh reiniciar): addons.py instala los addons de la semana que toque
  # por FECHA y el server prende con la semana nueva y su borde. Si algo falla antes de apagar
  # (p. ej. temporada.toml inválida), el server se queda prendido con la semana anterior.
  # After=respaldo: si el respaldo de las 05:00 sigue corriendo, espera a que termine.
  cat > /etc/systemd/system/zenicraft-semana.service <<EOF
[Unit]
Description=Abre la semana nueva de la temporada de ProyectinesCraft (reinicio)
After=docker.service zenicraft-respaldo.service

[Service]
Type=oneshot
User=$USUARIO
WorkingDirectory=$DIR_APP
ExecStart=/bin/bash $DIR_APP/scripts/zeni.sh reiniciar
EOF
  cat > /etc/systemd/system/zenicraft-semana.timer <<EOF
[Unit]
Description=Reinicia ProyectinesCraft para abrir la semana nueva de la temporada

[Timer]
OnCalendar=$cuando
Persistent=true

[Install]
WantedBy=timers.target
EOF
  # ZC_SEMANA es para probar en la PC: en el VPS le ganaría a la fecha y la semana nueva nunca abriría.
  # Quitarla es seguro: addons.py nunca regresa de semana (se queda en data/survival/zc_semana_max).
  if grep -q '^ZC_SEMANA=' "$DIR_APP/.env" 2>/dev/null; then
    sudo -u "$USUARIO" sed -i '/^ZC_SEMANA=/d' "$DIR_APP/.env"
    ok "Quité ZC_SEMANA de .env: desde ahora manda la fecha (sin bajar de la semana $(cat "$DIR_APP/data/survival/zc_semana_max" 2>/dev/null || echo 0))"
  fi
  systemctl daemon-reload
  systemctl enable --now zenicraft-semana.timer
  ok "Timer instalado. Próximo cambio de semana:"
  systemctl list-timers zenicraft-semana.timer --no-pager | sed -n '1,2p'
  info "Qué pasó el lunes: journalctl -u zenicraft-semana --no-pager | tail -40"
}

case "${1:-}" in
  base) paso_base ;;
  cerrar-root) paso_cerrar_root ;;
  respaldo) paso_respaldo ;;
  semana) paso_semana ;;
  *) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
