# ProyectinesCraft ⛏️

Server de Minecraft **Bedrock** para los amigos: BDS oficial + [Endstone](https://github.com/EndstoneMC/endstone) (plugins en Python), en Docker.
English version: [`README.md`](README.md).

## Estructura

```
compose.yaml         servicios: survival (Endstone) + broadcaster (solo en el VPS)
config/              FUENTE DE VERDAD de la config (va en git)
  server.properties    se copia a data/survival/ en cada arranque
  allowlist.json       quién puede entrar (no va en git: se crea desde allowlist.json.example)
scripts/
  zeni.sh            controlar el server (PC y VPS)
  deploy.sh          subir el repo al VPS y reiniciar (desde la PC)
  setup-vps.sh       preparar un VPS Debian 13 nuevo (una sola vez)
  lib.sh             colores y helpers
data/                ESTADO: mundo, binarios de BDS, logs, tokens (NO va en git)
```

## Uso diario

```bash
scripts/zeni.sh arrancar            # prende (copia config/ → data/)
scripts/zeni.sh logs                # log en vivo (Ctrl-C sale, el server sigue)
scripts/zeni.sh consola             # consola de BDS (salir: Ctrl-P, Ctrl-Q — NUNCA Ctrl-C)
scripts/zeni.sh estado              # contenedores, RAM/CPU, IP para conectarse
scripts/zeni.sh permitir "Gamertag" # allow-list (luego: reiniciar)
scripts/zeni.sh reiniciar
scripts/zeni.sh parar
```

En el VPS es igual: `ssh mc`, luego `cd zenicraft` y los mismos comandos.

## Probar en la PC con el celular

1. `scripts/zeni.sh arrancar` y `scripts/zeni.sh estado` → anota la IP.
2. En el cel (mismo WiFi): Jugar → Servidores → Agregar servidor → esa IP, puerto `19132`.
3. Tu gamertag tiene que estar en la allow-list (`cp config/allowlist.json.example config/allowlist.json` y edítalo).

## Subir cambios al VPS

```bash
git add -A && git commit -m "qué cambié"
scripts/deploy.sh
```

## Actualizar Minecraft

Cuando Mojang saca update, los clientes se actualizan solos y el server tiene que igualarlos:
1. Ver la versión nueva de Endstone en sus [releases](https://github.com/EndstoneMC/endstone/releases) y qué BDS soporta.
2. Cambiar el tag en `compose.yaml` → probar en la PC → commit → `scripts/deploy.sh`.
3. En cada update: revisar la sección Transport de `bedrock_server_how_to.html` (desde la 26.60 solo hay NetherNet).
