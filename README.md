# ProyectinesCraft: a self-hosted Minecraft Bedrock server

A private, allow-listed Minecraft **Bedrock** community server for a small group of friends. It runs in
production on a DigitalOcean droplet (Debian 13, Docker Compose). Friends join from phones, Windows PCs,
Xbox, PlayStation and Switch.

The game is the fun part. This repo is mostly the work around it: provisioning and hardening the host,
deploying, taking consistent daily backups and restoring them, tracking upstream versions, and writing
server-side plugins that stay up under a native API that segfaults when it's misused.

> **Language note:** the players are Spanish speakers, so code comments, script output, in-game text and
> the guide website are in **Spanish**. Identifiers are mostly Spanish too (`respaldo` = backup,
> `restaurar` = restore, `temporada` = season, `semana` = week). A Spanish README is in
> [`README.es.md`](README.es.md).

## At a glance

| | |
|---|---|
| Server | Official Bedrock Dedicated Server (BDS) + [Endstone](https://github.com/EndstoneMC/endstone) 0.11.15 (Python plugin API), image pinned by tag |
| Host | DigitalOcean droplet, Debian 13, Docker Compose, `ufw` + `fail2ban`, key-only SSH |
| Custom code | 5 Endstone plugins (Python 3.11, standard library only), a custom behavior/resource pack, patches for third-party add-ons |
| Ops tooling | Bash + Python scripts: provision, deploy, health check, backup, restore, season rollover |
| Scheduling | `systemd` timers: daily backup, weekly season rollover |
| Website | Static HTML/JS on Vercel (no build step): world map rendered from the world's LevelDB, add-on guide, recipe search |
| Size | About 7,000 lines of plugin Python, 3,700 lines of Python tooling and 1,100 lines of Bash (`wc -l`, comments included) |

## Architecture

```mermaid
flowchart LR
  subgraph Players
    mobile["Phone / Windows PC<br/>Bedrock client"]
    consoles["Xbox / PlayStation / Switch"]
  end

  subgraph Droplet["DigitalOcean droplet - Debian 13 - ufw + fail2ban"]
    subgraph Compose["Docker Compose (host network)"]
      bds["zenicraft-survival<br/>BDS + Endstone<br/>5 Python plugins"]
      bc["zenicraft-broadcaster<br/>MCXboxBroadcast<br/>(pinned by digest)"]
    end
    data[("data/<br/>world LevelDB, SQLite,<br/>JSON state")]
    timers["systemd timers<br/>05:00 daily backup<br/>Mon 05:10 season rollover"]
    backups[("respaldos/<br/>last 7 tar.gz")]
  end

  subgraph Dev["Dev PC (same compose file)"]
    repo["git repo<br/>config/ = source of truth"]
  end

  vercel["Static site on Vercel<br/>map + guide"]

  mobile -->|"NetherNet: TCP 19132 signaling<br/>+ UDP 19132 game"| bds
  consoles -->|"Friends tab"| bc
  bc -->|"relay to signaling"| bds
  consoles -.->|"fallback: BedrockConnect DNS"| bds
  bds --- data
  timers --> backups
  data --> backups
  repo -->|"deploy.sh: build wheels,<br/>rsync over SSH, restart"| bds
  backups -->|"bajar-respaldo.sh (rsync)"| repo
  data -->|"mapa.sh: snapshot world,<br/>render tiles"| vercel
```

The compose file is the same on the dev PC and in production. The `prod` profile, set in the host's `.env`,
only adds the console broadcaster. Everything that changes the server lives in `config/` and is committed.
Runtime state (world, databases, tokens) lives in `data/`, which is never committed.

## Components

| Component | Path | What it does |
|---|---|---|
| `zenicraft-hub` | `plugins/zenicraft-hub/` | Protected floating spawn. Compass menu built from forms, so console players don't need to type commands. **Two inventories per player** (spawn and survival), saved with atomic writes and an append-only history, then re-read after restore to confirm a match. **World border** that grows as the season advances (Bedrock has no `/worldborder`). Up to 3 saved beds plus a travel keyring. "Return to where you died" item. Intro camera, starter kit, in-game guide and an ideas mailbox. |
| `zenicraft-economia` | `plugins/zenicraft-economia/` | In-game currency ("Pines") in **SQLite**: parameterized queries, a `movimientos` transaction log and a daily bonus. Every plugin moves money only through `pagar()/cobrar()/saldo()`. The shop charges first and refunds if the items don't fit (all or nothing). |
| `zenicraft-temporada` | `plugins/zenicraft-temporada/` | Daily missions (3 per day, one per player type) and a weekly mission the whole server works on, tracked through game events and stored in SQLite. Rewards are marked delivered only after the payment commits, and pending ones are retried when the player rejoins. **Boss nights** run on the season schedule: arena, damage tracking, rewards and a Discord webhook announcement (the webhook URL lives in `data/`, not in git). |
| `zenicraft-minijuegos` | `plugins/zenicraft-minijuegos/` | Minigame engine (queue → countdown → playing → end) with Parkour (seeded tracks, records), Sumo, TNT Run and Lucky Block Wars. Arenas are generated outside the world border. **Lucky blocks** draw from 38 weighted outcomes in `config/lucky.toml`, and their TNT and creepers fake the explosion so they never destroy builds. Scheduled "lucky block rain" events. |
| `zenicraft-rol` | `plugins/zenicraft-rol/` | Jukebox that plays custom songs from a generated resource pack as positional mono sound. Weddings, with the ring charged only if the other player accepts. Meme sound effects with a per-player rate limit. |
| Custom packs | `packs/zenicraft_bp/`, `packs/zenicraft_rp_base/` | Lucky block (block, recipe, loot table), custom items and the spawn island split into `.mcstructure` pieces of at most 64 blocks. |
| Add-on patches | `parches/` | Small find/replace patches applied when third-party add-ons are extracted. Each search string must match **exactly once**, so an upstream update fails loudly instead of being half-patched. One patch makes a JavaScript add-on respect the Python plugin's protected zones, which the plugin publishes through a scoreboard. |
| Ops scripts | `scripts/` | See [Operations](#operations). |
| Guide website | `web/proyectinescraft/` | See [Guide website](#guide-website). |

## Declarative season config

A "season" is 4 weeks. Each week unlocks new third-party add-ons (24 scheduled), a bigger world border,
events and missions. All of it is declared in **one file**, [`config/temporada.toml`](config/temporada.toml).
The code only implements the *types* (event type, mission counter type), so moving a boss night or adding a
mission is a config change, not a code change.

```toml
[temporada]
inicio = 2026-11-02               # Monday of week 1
zona = "America/Mexico_City"
cambio_de_semana = "lunes 05:10"  # weekly rollover, after the 05:00 backup

[[semana]]
nombre = "Asentamiento"
borde = 1000                      # world border: -1000..1000 on X and Z
borde_nether = 500
addons = ["capytator", "simple-waystone", "..."]

[[evento]]
tipo = "noche_boss"               # implemented by zenicraft-temporada
cuando = ["miércoles 21:00", "sábado 21:00"]
```

The same file feeds several consumers:

- **Validation at startup.** `scripts/temporada.py` checks it (unknown add-on, bad day or time, unknown
  mission type...). If it is invalid, `zeni.sh` refuses to start the server and prints the errors.
- **Add-on installer.** `scripts/addons.py` installs only the add-ons of weeks that are already open. It
  writes a high-water mark so the server **never rolls back a week**, which would leave unknown blocks in the
  world.
- **Plugins.** The file ships *inside* each plugin wheel (hatch `force-include`) and is read with
  `importlib.resources`, so the plugins don't depend on server paths.
- **systemd timer.** `setup-vps.sh semana` derives the rollover timer's `OnCalendar` from
  `cambio_de_semana`, so the schedule exists in one place only.
- **Website.** `scripts/web.py` generates the site's season data from it, and the page computes the current
  week with the same rule.

[`config/addons.toml`](config/addons.toml) is only a catalog. It pins each add-on to an exact CurseForge
`file_id` so nothing updates on its own.

## Operations

### Provisioning a fresh VPS: [`scripts/setup-vps.sh`](scripts/setup-vps.sh)

Steps run on a fresh Debian 13 droplet (each one is safe to re-run):

1. `base` (as root): full upgrade, timezone, 2 GB swap with low swappiness, a non-root `zeni` user using the
   root SSH key, Docker from the official apt repo, **ufw** (deny incoming; `limit` on 22/tcp; 19132 TCP+UDP
   for the game), **fail2ban** for sshd, and **unattended-upgrades**.
2. `cerrar-root`, in a separate step and only after key login as `zeni` works: drops in
   `sshd_config.d/01-*.conf` with `PermitRootLogin no` and `PasswordAuthentication no`. The `01-` prefix wins
   over cloud-init's `50-` file. The script validates the config with `sshd -t` before reloading and prints
   the effective settings with `sshd -T`.
3. `respaldo`: installs the daily backup `systemd` service and timer (`Persistent=true`).
4. `semana`: installs the weekly season-rollover timer, derived from `temporada.toml`.

### Deploy: [`scripts/deploy.sh`](scripts/deploy.sh)

Runs from the dev PC. It warns about uncommitted changes, checks SSH, builds the plugin wheels with `uv`, then
`rsync --delete`s the tree to the droplet. Anchored excludes keep `data/`, `.env` and `respaldos/`
(backups) on the server safe. Before restarting, it asks for confirmation, because a restart kicks players.

### Day-to-day control: [`scripts/zeni.sh`](scripts/zeni.sh)

One entry point for the PC and the VPS: `arrancar`, `reiniciar` and `parar` (start, restart, stop), `logs`,
`estado` (status), `comando "<cmd>"` (send console commands without attaching), allow-list management, and
season status. A few issues it works around:

- **Clean shutdown.** Endstone's launcher (PID 1 in the container) ignores SIGTERM, so `docker stop` killed BDS
  after the grace period **without saving**. `zeni.sh` writes `stop` to the server console while Docker
  waits, then checks the log for `Quit correctly`.
- **Stale plugins.** pip won't reinstall a wheel with the same version number, so the installed copies of our
  plugins are deleted before each start.
- **Port in TIME_WAIT.** With host networking, a quick restart could fail with "port in use". It now waits
  for TIME_WAIT on the game port to clear.
- **Console broadcaster.** After every server restart it refreshes the broadcaster so consoles keep seeing
  the server.

### Health check: [`scripts/revisar-vps.sh`](scripts/revisar-vps.sh)

A read-only post-deploy check run from the PC. It probes the NetherNet signaling endpoint from the internet
(the same request a client makes), then checks container state, health and Docker restart counts, whether
the *previous* shutdown saved the world, that all 5 plugins loaded, and serious errors in the log since boot
(tracebacks, segfaults, packs that failed to load). It also verifies the add-on patch is live and the
broadcaster restarted after the server.

### Backups: [`scripts/respaldo.sh`](scripts/respaldo.sh)

A `systemd` timer runs it daily at 05:00 (server time):

1. Runs a `PRAGMA wal_checkpoint(TRUNCATE)` on every plugin SQLite database so each `.db` file is
   self-contained.
2. Sends `save hold` to BDS, which flushes the world and freezes writes, so the copy is consistent.
3. Writes a `tar.gz` of `data/`, then sends `save resume`.
4. Keeps the last 7 archives.

[`scripts/bajar-respaldo.sh`](scripts/bajar-respaldo.sh) pulls the archives to the dev PC with `rsync`. A
backup that only exists on the same server doesn't count.

### Restore: [`scripts/restaurar.sh`](scripts/restaurar.sh)

1. Checks that the archive is readable (`tar -tzf`) **before touching anything**.
2. Asks you to type `restaurar` to confirm, unless you pass `--si`.
3. Stops the server cleanly, so the data set aside is saved too.
4. Moves the current `data/` to `data-reemplazada-<timestamp>` instead of deleting it.
5. Extracts the backup. **If extraction fails, it puts the previous data back** and starts the server again.
6. Starts the server.

### Version pinning and upgrades

- The Endstone image is pinned by tag (never `latest`). Each Endstone release supports exactly one BDS
  version, and Bedrock clients auto-update, so an upgrade means bumping the tag, testing locally, then
  deploying.
- MCXboxBroadcast only publishes `latest`, so it is pinned by **sha256 digest**.
- Third-party add-ons are pinned to exact CurseForge file IDs. The installer checks the download size against
  CurseForge's metadata and guards against **zip-slip** when extracting.

### Networking

Bedrock 1.26.60 removed RakNet from clients, leaving only NetherNet: HTTP signaling on TCP 19132 and game
traffic on UDP 19132. Behind Docker's NAT, BDS handed clients the container's internal IP (Mojang bug
BDS-23108). The server therefore uses `network_mode: host`, which also means `ufw` actually controls its
ports. Ports published by Docker would bypass `ufw`. The image's built-in health check (a RakNet ping) no
longer applies, so compose replaces it with an HTTP check against the signaling endpoint.

## Guide website

`web/proyectinescraft/` is plain HTML, CSS and JS with no build step, deployed to Vercel. All text is inserted
with `textContent`, never `innerHTML`.

- **World map.** [`scripts/mapa.py`](scripts/mapa.py) reads a snapshot of the Bedrock world's **LevelDB**
  directly (subchunk palettes, block entities, structure bounding boxes) using amulet-leveldb, amulet-nbt,
  numpy and Pillow. It renders 256 px tiles for Leaflet and markers for villages, dungeons, bosses and
  *unopened* loot chests. Unopened chests still carry their `LootTable` field, which is how the map tells them
  apart. What gets marked is declared in `config/mapa.toml`.
- **Terrain pregeneration.** [`scripts/pregenerar.py`](scripts/pregenerar.py) uses ticking areas so
  each week's new ring of terrain gets generated, then places and removes a `structure_void` in every chunk
  so that BDS writes it to disk. BDS doesn't save chunks that haven't changed.
- **Add-on guide and recipe search.** Recipes and icons come from Mojang's `bedrock-samples` and from the
  season's add-ons. The search tolerates typos, plurals, English names and local slang.
- **No hand-copied numbers.** [`scripts/web.py`](scripts/web.py) builds the site data from the same config
  files the server uses (season, shop prices, minigames, lucky outcomes). It even reads the compass menu
  buttons from the plugin source, so the site and the game can't drift apart.

## Run it locally

Requirements: a Linux host (the compose file uses host networking), Docker with the Compose plugin,
Python 3.11+ and [`uv`](https://github.com/astral-sh/uv). `ffmpeg` is only needed if you add jukebox songs.

```bash
cp config/allowlist.json.example config/allowlist.json      # put your Xbox gamertag here
cp config/permissions.json.example config/permissions.json  # optional: your XUID as operator
echo "ZC_SEMANA=0" > .env      # week 0: vanilla + our own packs, no third-party add-ons needed

scripts/zeni.sh arrancar       # builds the plugin wheels and resource pack, copies config, starts BDS
scripts/zeni.sh logs           # watch the 5 plugins load (Ctrl-C leaves the server running)
scripts/zeni.sh estado         # shows the IP to connect to (port 19132, same Wi-Fi)
scripts/zeni.sh colocar-hub    # optional: places the floating spawn island
```

To load the season's add-ons, run `python3 scripts/addons.py` (it downloads them from CurseForge into
`packs/terceros/`, which is gitignored), then set `ZC_SEMANA=1..4`. The map and recipe tools need a separate
venv with amulet-core (see `scripts/importar-build.py`).

## Lessons learned (Endstone 0.11 / BDS)

Each of these crashed the server or lost data at least once. Each one is now encoded in the code and
explained in comments:

- **Never keep a `Player` or `Actor` object across ticks.** If the entity is gone, `is_valid` doesn't
  return `False`; it **segfaults** inside pybind. Plugins store the XUID or name and look the entity up again
  each time. Mobs get a scoreboard tag and are found again by tag.
- **Read `event.player` before scheduling a lambda.** Reading `event.*` later segfaults.
- **The native per-player scoreboard / sidebar API crashes the server** (`SIGSEGV` in `Level::tick`). It was
  found in `crash_reports/` after 8 crashes in 8 joins. Scoreboards are driven with vanilla commands instead,
  and the balance is shown on the action bar.
- **`ItemStack.nbt` is only the item's `tag`**, without its name, count or damage value. Saving just `.nbt`
  silently emptied inventories. The plugin now saves all four fields and runs a round-trip self-test at
  startup.
- **Assigning `event.block_list` on explosion events segfaults.** Protection cancels the whole explosion
  instead.
- **Docker PID 1 doesn't forward signals**, so a clean shutdown means writing `stop` to the console (see
  Operations).
- **Resource-pack version components must be ≤ 65535.** With larger values BDS silently ignores the pack. The
  generated pack's version is derived from a hash of its contents, so clients re-download it only when
  something actually changed.

## Known gaps

- No automated test suite. Verification is a local server plus a phone on the same Wi-Fi, startup
  self-checks, and `revisar-vps.sh` after each deploy.
- The off-site backup copy (`bajar-respaldo.sh`) is pulled by hand, not on a schedule.
- `deploy.sh` doesn't take a backup before deploying yet (marked `TODO` in the script).

## Repository layout

```
compose.yaml          services: survival (BDS + Endstone) and broadcaster (prod profile only)
config/               source of truth: server.properties, season, economy, minigames, lucky blocks, map, web
plugins/              5 Endstone plugins, each built as a wheel with hatchling
packs/                our behavior pack and the fixed part of our resource pack
parches/              patches applied to third-party add-ons at extraction time
scripts/              ops tooling (bash + python, standard library unless noted)
web/proyectinescraft/ static guide website (map, add-on guide, recipe search)
data/                 runtime state on each host (gitignored)
```

## Third-party content and credits

- [Endstone](https://github.com/EndstoneMC/endstone), [MCXboxBroadcast](https://github.com/MCXboxBroadcast/Broadcaster)
  and [BedrockConnect](https://github.com/Pugmatt/BedrockConnect) make the server and console access possible.
- Third-party add-ons are **not** redistributed. Most are "All Rights Reserved", so `scripts/addons.py`
  downloads them from CurseForge at install time. Only small patch files live in `parches/`.
- The spawn island is "Lobby in japanese style - floating island" by Danchik1949
  ([Planet Minecraft](https://www.planetminecraft.com/project/lobby-in-japanese-style-floating-island/)),
  converted to Bedrock structures with `scripts/importar-build.py`. The converted `.mcstructure` files are
  not included in this repo; regenerate them from the original download with that script.
- Add-on icons used by the guide website are not included either (they belong to their authors), so a local
  build of the guide shows placeholders where the add-on logos would be.
- Jukebox songs (`musica/`) aren't included. The public catalog in `config/rocola.toml` is empty.
