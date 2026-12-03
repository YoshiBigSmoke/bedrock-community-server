#!/usr/bin/env python3
"""granja.py — pone una granja de los planos enfrente de un jugador. Corre DONDE está el server (repo raíz).

No se llama directo: lo manda scripts/granja-vps.sh (al VPS por ssh, o --local en tu PC).

    granja.py                          lista las granjas (config/taller.toml)
    granja.py <slug> [dirección]       enfrente del jugador ZENI_YO, hacia donde mira o
                                       hacia norte/sur/este/oeste
    granja.py <slug> en x y z          con la esquina de abajo (la de x y z menores) en x y z
    granja.py redstone <slug> x y z    solo vuelve a poner la redstone de una granja ya puesta en x y z
    granja.py prueba <slug> [dir]      dice dónde quedaría y si se puede, SIN ponerla

Cómo (lo mismo que hacía el plugin del Taller, que se quitó el 3-nov):
1. `querytarget` da dónde está y hacia dónde mira. Tiene que estar conectado y en el survival (modos.json).
2. La caja queda enfrente: centrada a lo ancho, a 2 bloques, con la base a la altura de sus pies (o donde diga
   `en x y z`). No puede salirse del borde (el que dice el log al prender) ni encimarse con el spawn, las zonas
   protegidas, otra granja de granjas.json o un jugador. Una tickingarea `zc_granja` mantiene la zona cargada
   mientras se arma (sin ella, lejos de los jugadores /structure load no hace nada).
3. `/structure load taller:<slug> ... layer_by_layer`: se arma capa por capa (bloque por bloque tiraba los
   letreros que sostienen el agua y la lava).
4. Cuando TERMINA (se espera aquí, con el reloj del server: con el de la PC se adelantó la 1ª vez), se quita y
   se vuelve a poner toda su redstone (`<slug>.json` de scripts/taller.py): /structure load la deja congelada
   como estaba en el mundo del autor y las tolvas de los clasificadores se quedan atoradas.
5. Se anota en data/survival/granjas.json.

Los comandos van por la consola con el método de consola-vps.sh: la conexión se CORTA (SIGTERM a `script`)
antes de que la consola reciba el fin de entrada (el 2-nov un fin de entrada coincidió con un apagado).
Solo librería estándar: el VPS no tiene venv.
"""
import json
import math
import os
import re
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path.cwd()
PLANOS = RAIZ / "packs/zenicraft_bp/structures/taller"
CATALOGO = RAIZ / "config/taller.toml"
HUB = RAIZ / "plugins/zenicraft-hub/src/endstone_zenicraft_hub/config.toml"
DATOS = RAIZ / "data/survival"
CONTENEDOR = "zenicraft-survival"
YO = os.environ.get("ZENI_YO") or "Player1"  # tu gamertag
ESPACIO = 2  # bloques entre el jugador y la granja
# yaw de Bedrock (0 = sur) → (nombre, dx, dz) hacia donde mira
DIRECCIONES = [("sur", 0, 1), ("oeste", -1, 0), ("norte", 0, -1), ("este", 1, 0)]
ALTO_OJOS = 1.62  # querytarget da la posición de los ojos


def ok(t): print(f"\033[0;32m[+] {t}\033[0m", flush=True)
def err(t): print(f"\033[0;31m[-] {t}\033[0m", flush=True)
def warn(t): print(f"\033[1;33m[!] {t}\033[0m", flush=True)
def info(t): print(f"\033[0;35m[~] {t}\033[0m", flush=True)


# ---------- la consola del server ----------

def ahora_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log_desde(desde: str) -> list[str]:
    """Lo que dijo el server desde `desde` (UTC), sin colores ni el "> " del prompt."""
    r = subprocess.run(["docker", "logs", "--since", desde, CONTENEDOR], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    limpio = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", r.stdout + r.stderr).replace("\r", "")
    return [re.sub(r"^(> *)+", "", l) for l in limpio.splitlines()]


def consola(comandos: list[str], pausa: float = 1.0) -> list[str]:
    """Manda los comandos a la consola y regresa lo que contestó el server."""
    desde = ahora_utc()
    p = subprocess.Popen(["script", "-qfec", f"docker attach --sig-proxy=false {CONTENEDOR}", "/dev/null"],
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        for c in comandos:
            p.stdin.write(f"{c}\r".encode())
            p.stdin.flush()
            time.sleep(pausa)
        time.sleep(2)
    finally:
        p.terminate()  # ANTES de cerrar la entrada (si no, la consola recibe el fin de entrada)
        p.wait(timeout=10)
        p.stdin.close()
    time.sleep(1)
    return log_desde(desde)


def sin_hora(linea: str) -> str:
    return re.sub(r"^.*?\[[0-9:]+ [A-Z]+\]: ?", "", linea)


# ---------- el jugador ----------

def en_survival(nombre: str) -> bool:
    """¿Conectado (último connected/disconnected desde que prendió) y en el survival (modos.json del hub)?"""
    inicio = subprocess.run(["docker", "inspect", "-f", "{{.State.StartedAt}}", CONTENEDOR],
                            capture_output=True, text=True).stdout.strip()
    if not inicio:
        err("El server no está corriendo")
        return False
    xuid, conectado = None, False
    for l in log_desde(inicio.split(".")[0] + "Z"):
        m = re.search(r"Player (connected|disconnected): (.+?), xuid: (\d+)", l)
        if m and m.group(2) == nombre:
            conectado, xuid = m.group(1) == "connected", m.group(3)
    if not conectado:
        err(f"{nombre} no está conectado")
        return False
    try:
        modos = json.loads((DATOS / "plugins/zenicraft_hub/modos.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        modos = {}
    if modos.get(xuid) != "survival":
        err(f"{nombre} está en el spawn (o en un minijuego): que entre al survival por el pozo")
        return False
    return True


def querytarget(selector: str) -> list[dict] | None:
    """Dimensión (0 = overworld), posición de los OJOS y yRot de cada jugador que agarra el selector."""
    lineas = [sin_hora(l) for l in consola([f"querytarget {selector}"])]
    try:
        i = next(i for i, l in enumerate(lineas) if l.startswith("Target data:"))
        j = next(j for j in range(i, len(lineas)) if lineas[j].rstrip() == "]")
    except StopIteration:
        err(f"querytarget no contestó: {' | '.join(lineas[-4:])}")
        return None
    return json.loads("\n".join([lineas[i].removeprefix("Target data:")] + lineas[i + 1:j + 1]))


# ---------- dónde se puede ----------

def borde() -> int | None:
    """El borde con el que prendió el server (lo calcula el hub con la semana; aquí solo se lee)."""
    inicio = subprocess.run(["docker", "inspect", "-f", "{{.State.StartedAt}}", CONTENEDOR],
                            capture_output=True, text=True).stdout.strip()
    lim = None
    for l in log_desde(inicio.split(".")[0] + "Z"):
        m = re.search(r"Borde del mundo \(semana \d+\): ±(\d+)", l)
        if m:
            lim = int(m.group(1))
    return lim


def se_enciman(a, b) -> bool:
    """Dos cajas (x0, y0, z0, x1, y1, z1), esquinas inclusivas en cualquier orden, ¿comparten algún bloque?"""
    return all(max(min(a[i], a[i + 3]), min(b[i], b[i + 3])) <= min(max(a[i], a[i + 3]), max(b[i], b[i + 3]))
               for i in range(3))


def lugar_prohibido(caja: tuple) -> str | None:
    x0, y0, z0, x1, y1, z1 = caja
    if y1 > 319:
        return f"No cabe de alto: llegaría a y={y1} (máximo 319)"
    lim = borde()
    if lim is None:
        return "No encontré el borde en el log del server (\"Borde del mundo\"): no me arriesgo"
    if max(abs(x0), abs(x1), abs(z0), abs(z1)) > lim:
        return f"Se saldría del borde (±{lim})"
    hub = tomllib.loads(HUB.read_text(encoding="utf-8"))
    zonas = [(*hub["hub"]["min"], *hub["hub"]["max"]), *hub["zonas_protegidas"]["extra"]]
    if any(se_enciman(caja, z) for z in zonas):
        return "Pisaría el spawn o una zona protegida"
    for o in granjas_puestas():
        sx, sy, sz = o["tamano"]
        if se_enciman(caja, (o["x"], o["y"], o["z"], o["x"] + sx - 1, o["y"] + sy - 1, o["z"] + sz - 1)):
            return f"Se encimaría con la {o['slug']} que está en {o['x']} {o['y']} {o['z']}"
    x0, y0, z0, x1, y1, z1 = caja
    for t in querytarget("@a") or []:
        p = t["position"]
        if t["dimension"] == 0 and se_enciman((x0 - 1, y0 - 2, z0 - 1, x1 + 1, y1 + 1, z1 + 1), (p["x"], p["y"], p["z"]) * 2):
            return f"Hay un jugador adentro ({math.floor(p['x'])} {math.floor(p['y'])} {math.floor(p['z'])}): quedaría enterrado"
    return None


def granjas_puestas() -> list[dict]:
    try:
        return json.loads((DATOS / "granjas.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []


# ---------- la obra ----------

def catalogo() -> list[dict]:
    lista = []
    for g in tomllib.loads(CATALOGO.read_text(encoding="utf-8")).get("granja", []):
        resumen = PLANOS / f"{g['slug']}.json"
        if (PLANOS / f"{g['slug']}.mcstructure").exists() and resumen.exists():
            lista.append({**g, **json.loads(resumen.read_text(encoding="utf-8"))})
    return lista


def poner_redstone(g: dict, x0: int, y0: int, z0: int) -> bool:
    """Quitar toda y volver a ponerla (con /setblock, que sí avisa a los vecinos)."""
    r = g["redstone"]
    if not r:
        return True
    cmds = [f"setblock {x0 + dx} {y0 + dy} {z0 + dz} air" for dx, dy, dz, _ in r]
    cmds += [f"setblock {x0 + dx} {y0 + dy} {z0 + dz} {b}" for dx, dy, dz, b in r]
    info(f"Reponiendo su redstone: {len(cmds)} comandos (~{math.ceil(len(cmds) * 0.09)} s)")
    log = consola(cmds, pausa=0.08)
    puestos = sum(l.count("Block placed") for l in log)
    fallas = [sin_hora(l) for l in log if "ERROR" in l]
    if puestos == len(cmds):
        ok(f"Redstone: {puestos} de {len(cmds)}")
        return True
    warn(f"Redstone: solo {puestos} de {len(cmds)}. Errores: {sorted(set(fallas))[:3]}")
    warn(f"Vuelve a intentar: scripts/granja-vps.sh redstone {g['slug']} {x0} {y0} {z0}")
    return False


def anotar(g: dict, x0: int, y0: int, z0: int, direccion: str) -> None:
    archivo = DATOS / "granjas.json"
    obras = granjas_puestas()
    obras.append({"slug": g["slug"], "quien": YO, "x": x0, "y": y0, "z": z0, "tamano": g["tamano"],
                  "hacia": direccion, "cuando": time.strftime("%Y-%m-%d %H:%M")})
    tmp = archivo.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obras, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, archivo)


def poner(g: dict, direccion: str | None = None, de_prueba: bool = False, en: tuple | None = None) -> bool:
    sx, sy, sz = g["tamano"]
    if en is None:
        if not en_survival(YO):
            return False
        t = next(iter(querytarget(f'"{YO}"') or []), None)
        if t is None:
            return False
        if t["dimension"] != 0:
            err("Las granjas van en el mundo normal (está en el Nether o el End)")
            return False
        pos = t["position"]
        px, py, pz = math.floor(pos["x"]), math.floor(pos["y"] - ALTO_OJOS + 0.05), math.floor(pos["z"])
        mira = DIRECCIONES[round((t["yRot"] % 360) / 90) % 4][0]
        hacia, dx, dz = next(d for d in DIRECCIONES if d[0] == (direccion or mira))
        if dz:
            x0, z0 = px - sx // 2, (pz + ESPACIO if dz > 0 else pz - ESPACIO - sz + 1)
        else:
            x0, z0 = (px + ESPACIO if dx > 0 else px - ESPACIO - sx + 1), pz - sz // 2
        y0 = py
        info(f"{YO} está en {px} {py} {pz} mirando al {mira}. {g['nombre']} hacia el {hacia}:")
    else:
        (x0, y0, z0), hacia = en, "en"
    caja = (x0, y0, z0, x0 + sx - 1, y0 + sy - 1, z0 + sz - 1)
    info(f"{g['nombre']} ({sx}×{sz}, {sy} de alto): x {caja[0]}..{caja[3]}, y {caja[1]}..{caja[4]}, z {caja[2]}..{caja[5]}")
    motivo = lugar_prohibido(caja)
    if motivo:
        err(f"Aquí no: {motivo}.")
        return False
    if de_prueba:
        ok("Sí cabe (prueba: no puse nada)")
        return True
    seg = int(g["segundos"])
    # La zona cargada aunque no haya nadie cerca (se quita al final, pase lo que pase: el límite es 10)
    consola(["tickingarea remove zc_granja", f"tickingarea add {' '.join(map(str, caja))} zc_granja"])
    try:
        time.sleep(5)
        log = consola([f"structure load taller:{g['slug']} {x0} {y0} {z0} 0_degrees none layer_by_layer {seg} true true"])
        if not any("Loaded a structure" in l for l in log):
            err(f"No empezó la obra: {' | '.join(sin_hora(l) for l in log[-3:])}")
            return False
        ok(f"Se está armando ({seg} s)")
        time.sleep(seg + 5)  # el reloj de AQUÍ (el del server), no el de la PC
        listo = poner_redstone(g, x0, y0, z0)
        anotar(g, x0, y0, z0, hacia)
    finally:
        consola(["tickingarea remove zc_granja"])
    ok(f"{g['nombre']} lista en {x0} {y0} {z0} (anotada en data/survival/granjas.json)")
    consola([f'title "{YO}" actionbar Granja lista'])  # sin § ni acentos: la consola los puede revolver
    return listo


def main() -> int:
    granjas = {g["slug"]: g for g in catalogo()}
    a = sys.argv[1:]
    if not a:
        for g in granjas.values():
            x, y, z = g["tamano"]
            cerca = "con alguien cerca" if g.get("necesita_jugador") else "trabaja sola"
            print(f"  {g['slug']:10} {g['nombre']:22} {x}×{z}, {y} de alto · {cerca}")
        return 0
    if a[0] == "redstone" and len(a) == 5 and a[1] in granjas:
        return 0 if poner_redstone(granjas[a[1]], *(int(v) for v in a[2:5])) else 1
    prueba = a[0] == "prueba"
    a = a[1:] if prueba else a
    if a and a[0] in granjas:
        if len(a) == 1 or (len(a) == 2 and a[1] in {d[0] for d in DIRECCIONES}):
            return 0 if poner(granjas[a[0]], a[1] if len(a) == 2 else None, prueba) else 1
        if len(a) == 5 and a[1] == "en":
            return 0 if poner(granjas[a[0]], None, prueba, tuple(int(v) for v in a[2:5])) else 1
    err("Uso: granja-vps.sh [prueba] <slug> [norte|sur|este|oeste | en x y z] | redstone <slug> x y z. "
        f"Granjas: {', '.join(granjas)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
