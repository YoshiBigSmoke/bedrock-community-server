#!/usr/bin/env python3
"""pregenerar.py — genera de una vez TODO el terreno dentro del borde, para que el mapa de la web salga completo.

    python3 scripts/pregenerar.py           genera lo que falte hasta el borde de la semana instalada
    python3 scripts/pregenerar.py --plan    solo dice qué haría (cuántas áreas, cuánto tarda más o menos)
    (atajo: scripts/zeni.sh pregenerar)

Corre donde está el server (en el VPS: `ssh mc`, `cd zenicraft`). Solo librería estándar.

Por qué hace falta: Bedrock genera el terreno solo alrededor de los jugadores. Lo que nadie ha
visitado no existe en el disco, y el mapa (scripts/mapa.py) solo puede dibujar lo que existe.

Cómo lo hace:
  1. `/tickingarea add ... preload`: BDS carga esas zonas aunque no haya nadie cerca, y al
     cargarlas las GENERA (terreno, árboles, aldeas, estructuras de los addons).
  2. Truco: BDS solo guarda en el disco los chunks en los que algo CAMBIÓ. Uno recién generado
     no cuenta. Por eso ponemos y quitamos un bloque invisible (structure_void) en el techo del
     mundo: y=319 (aire) en el overworld y y=127 (el techo de bedrock) en el Nether. Si el /fill
     dice "outside of the world", la zona todavía no carga: esperamos y lo reintentamos.
  3. Quitamos esas tickingareas (por nombre: la de la arena de bosses, zc_arena, se queda).

MUY IMPORTANTE — cuándo correrlo:
  Las estructuras de los addons (aldeas Phoenix, Trek, mazmorras...) solo aparecen en terreno
  generado DESPUÉS de abrir su semana. Por eso esto se corre justo después del reinicio que abre
  la semana (lunes 05:00) y solo hasta el borde de esa semana: cada semana estrena su anillo.
  Si la semana del calendario es más nueva que la instalada, se niega (reinicia primero).

Lo que ya se generó se anota en data/survival/zc_pregenerado.json ({"overworld": 1000, "nether": 500}):
la siguiente vez solo se hace el anillo nuevo.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import temporada  # noqa: E402  (scripts/temporada.py)

RAIZ = Path(__file__).resolve().parent.parent

LADO = 10          # cada tickingarea = 10×10 chunks (160×160 bloques); BDS acepta hasta 100 chunks por área
MAX_AREAS = 10     # BDS no deja tener más de 10 tickingareas
POR_LOTE = 8       # como mucho; si otros ya ocupan algunas (zc_arena, Digital Storage...) se usan menos
ESPERA = 25        # segundos para que un lote cargue (en la PC tarda ~15; el VPS tiene 2 núcleos)
EXTRA_LOTE = 30    # segundos que se van en teclear los comandos de cada lote
REINTENTOS = 6

# dimensión: (prefijo de los comandos, y del bloque que se cambia, bloque que hay ahí)
DIMENSIONES = {
    "overworld": ("", 319, "air"),
    "nether": ("execute in nether run ", 127, "bedrock"),
}

COLOR = {"C": "\033[0;36m\033[1m", "G": "\033[0;32m", "Y": "\033[0;33m", "R": "\033[0;31m", "M": "\033[0;35m", "N": "\033[0m"}


def titulo(t): print(f"\n{COLOR['C']}[*] {t}{COLOR['N']}")
def ok(t): print(f"{COLOR['G']}[+] {t}{COLOR['N']}")
def warn(t): print(f"{COLOR['Y']}[!] {t}{COLOR['N']}")
def info(t): print(f"{COLOR['M']}[~] {t}{COLOR['N']}")
def err(t): print(f"{COLOR['R']}[-] {t}{COLOR['N']}")


# ---------------------------------------------------------------- hablar con BDS
def mandar(contenedor: str, comandos: list[str], pausa: float = 0.5) -> None:
    """Igual que mandar_comandos de zeni.sh: le "teclea" cada comando a la consola por una terminal
    falsa (`script`) pegada al contenedor, y se suelta con Ctrl-P Ctrl-Q SIN apagar el server.
    --sig-proxy=false: si a este script lo cortan (Ctrl-C, kill, se cae el ssh), docker attach NO le pasa la
    señal a BDS. Sin eso, el 29-oct cada corte apagó el server de producción (dos veces)."""
    p = subprocess.Popen(["script", "-qfec", f"docker attach --sig-proxy=false --detach-keys=ctrl-p,ctrl-q {contenedor}",
                          "/dev/null"],
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    for c in comandos:
        p.stdin.write(f"{c}\r".encode()); p.stdin.flush()
        time.sleep(pausa)
    time.sleep(1)
    p.stdin.write(b"\x10\x11"); p.stdin.flush()
    try:
        p.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        p.kill()


def log_desde(contenedor: str, desde: float) -> list[str]:
    r = subprocess.run(["docker", "logs", "--since", f"{desde:.0f}", contenedor], capture_output=True, text=True)
    limpio = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", r.stdout + r.stderr)
    return limpio.splitlines()


def resultados_fill(lineas: list[str]) -> list[bool]:
    """Una entrada por cada /fill que respondió, en orden: True = la zona estaba cargada."""
    res = []
    for l in lineas:
        if "blocks filled" in l or "No blocks were filled" in l:
            res.append(True)
        elif "outside of the world" in l or "not loaded" in l.lower():
            res.append(False)
    return res


# ---------------------------------------------------------------- el plan
def areas(borde: int, hecho: int) -> list[tuple[int, int, int, int]]:
    """Cuadros de LADO×LADO chunks que cubren [-borde, borde]², sin los que ya caen completos dentro
    de lo que se generó antes ([-hecho, hecho]²). Regresa esquinas en bloques (x0, z0, x1, z1)."""
    c0, c1 = -borde // 16 - 1, borde // 16          # un chunk de margen del lado negativo
    a0 = (c0 // LADO) * LADO
    res = []
    for cx in range(a0, c1 + 1, LADO):
        for cz in range(a0, c1 + 1, LADO):
            x0, z0, x1, z1 = cx * 16, cz * 16, (cx + LADO) * 16 - 1, (cz + LADO) * 16 - 1
            if hecho and -hecho <= x0 and x1 <= hecho and -hecho <= z0 and z1 <= hecho:
                continue
            res.append((x0, z0, x1, z1))
    # del centro hacia afuera: si se interrumpe, lo cercano al spawn ya quedó
    res.sort(key=lambda a: max(abs(a[0] + a[2]), abs(a[1] + a[3])))
    return res


def areas_ocupadas(contenedor: str) -> int:
    """Cuántas tickingareas hay ya (de otros: la arena de bosses, addons...). Primero quita las nuestras
    que hayan quedado de una corrida interrumpida."""
    nuestras = [f"{pre}tickingarea remove zc_pg{i}" for pre, _, _ in DIMENSIONES.values() for i in range(POR_LOTE)]
    mandar(contenedor, nuestras, pausa=0.3)
    time.sleep(2)                     # que las respuestas de los "remove" queden antes de `desde`
    desde = time.time()
    mandar(contenedor, ["tickingarea list all-dimensions"])
    time.sleep(1)
    return sum(1 for l in log_desde(contenedor, desde) if re.search(r"INFO\]: - \S+:", l))


def generar(contenedor: str, dim: str, lista: list[tuple[int, int, int, int]], espera: int, por_lote: int) -> int:
    pre, y, bloque = DIMENSIONES[dim]
    fallidas = 0
    lotes = [lista[i:i + por_lote] for i in range(0, len(lista), por_lote)]
    t0 = time.time()
    for n, lote in enumerate(lotes, start=1):
        nombres = [f"zc_pg{i}" for i in range(len(lote))]
        mandar(contenedor, [f"{pre}tickingarea add {x0} 0 {z0} {x1} 0 {z1} {nom} true"
                            for (x0, z0, x1, z1), nom in zip(lote, nombres)])
        time.sleep(espera)
        pendientes = list(range(len(lote)))
        for intento in range(REINTENTOS):
            desde = time.time() - 1
            cmds = []
            for i in pendientes:
                x0, z0, x1, z1 = lote[i]
                cmds += [f"{pre}fill {x0} {y} {z0} {x1} {y} {z1} structure_void replace {bloque}",
                         f"{pre}fill {x0} {y} {z0} {x1} {y} {z1} {bloque} replace structure_void"]
            mandar(contenedor, cmds, pausa=0.4)
            time.sleep(1)
            res = resultados_fill(log_desde(contenedor, desde))
            if len(res) != len(cmds):
                warn(f"lote {n}: esperaba {len(cmds)} respuestas de /fill y llegaron {len(res)}; reintento")
                time.sleep(5)
                continue
            # un área queda lista si sus DOS fill respondieron (el segundo devuelve el bloque original)
            pendientes = [i for k, i in enumerate(pendientes) if not (res[2 * k] and res[2 * k + 1])]
            if not pendientes:
                break
            time.sleep(10)
        fallidas += len(pendientes)
        mandar(contenedor, [f"{pre}tickingarea remove {nom}" for nom in nombres])
        hechas = min(n * por_lote, len(lista))
        resta = (time.time() - t0) / n * (len(lotes) - n)
        info(f"{dim}: lote {n}/{len(lotes)} · {hechas}/{len(lista)} áreas"
             + (f" · {len(pendientes)} sin cargar" if pendientes else "")
             + f" · faltan ~{resta / 60:.0f} min")
    return fallidas


def main():
    sys.stdout.reconfigure(line_buffering=True)   # que el avance se vea aunque la salida vaya a un archivo
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan", action="store_true", help="solo decir qué haría")
    ap.add_argument("--contenedor", default="zenicraft-survival")
    ap.add_argument("--espera", type=int, default=ESPERA, help="segundos para que cargue cada lote")
    ap.add_argument("--datos", type=Path, default=RAIZ / "data" / "survival", help="carpeta del server (para pruebas)")
    ap.add_argument("--borde", type=int, help="a mano: hasta dónde en el overworld (si no, el de la semana)")
    ap.add_argument("--borde-nether", type=int, help="a mano: hasta dónde en el Nether")
    ap.add_argument("--forzar", action="store_true",
                    help="generar aunque no haya addons instalados (semana 0): las estructuras de los addons NO saldrían ahí")
    a = ap.parse_args()

    t = temporada.cargar()
    estado = a.datos / "zc_pregenerado.json"
    marca = a.datos / "zc_semana_max"   # la semana cuyos addons están instalados (la escribe addons.py)
    instalada = int(marca.read_text().strip()) if marca.exists() else 0
    calendario = temporada.semana_por_fecha(t)
    titulo(f"Pregenerar el mundo — semana instalada {instalada} (calendario: {calendario})")
    if instalada == 0 and not a.forzar:
        err("Todavía no hay addons instalados (semana 0). Si genero ahora, las estructuras de los addons de la"
            " semana 1 (aldeas Phoenix...) ya NO saldrían en todo ese terreno. Córrelo después del reinicio del lunes.")
        sys.exit(1)
    if calendario > instalada and not a.forzar:
        err(f"El calendario ya va en la semana {calendario} pero el server tiene instalada la {instalada}."
            " Reinicia primero (scripts/zeni.sh reiniciar) para que se instalen sus addons.")
        sys.exit(1)
    semana = t["semana"][max(instalada, 1) - 1]
    objetivo = {"overworld": a.borde or semana["borde"], "nether": a.borde_nether or semana["borde_nether"]}
    hecho = json.loads(estado.read_text()) if estado.exists() else {}

    planes = {}
    for dim, borde in objetivo.items():
        antes = hecho.get(dim, 0)
        if antes >= borde:
            ok(f"{dim}: ya está generado hasta ±{antes}")
            continue
        planes[dim] = areas(borde, antes)
        info(f"{dim}: de ±{antes} a ±{borde} → {len(planes[dim])} áreas de {LADO}×{LADO} chunks"
             f" (~{len(planes[dim]) / POR_LOTE * (a.espera + EXTRA_LOTE) / 60:.0f} min)")
    if not planes:
        ok("Nada que generar. Ya puedes dibujar el mapa (desde la PC: scripts/mapa.sh).")
        return
    if a.plan:
        return
    corriendo = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", a.contenedor],
                               capture_output=True, text=True).stdout.strip()
    if corriendo != "true":
        err(f"El contenedor {a.contenedor} no está corriendo (scripts/zeni.sh arrancar)")
        sys.exit(1)
    warn("Mientras corre, el server va a ir más lento: mejor sin nadie conectado.")
    ocupadas = areas_ocupadas(a.contenedor)
    por_lote = min(POR_LOTE, MAX_AREAS - ocupadas)
    if por_lote < 1:
        err(f"Ya hay {ocupadas} tickingareas ocupadas (máximo {MAX_AREAS}): no cabe ninguna más. Revisa: tickingarea list all-dimensions")
        sys.exit(1)
    info(f"Hay {ocupadas} tickingareas de otros; uso {por_lote} a la vez")

    for dim, lista in planes.items():
        titulo(f"Generando {dim} hasta ±{objetivo[dim]}")
        fallidas = generar(a.contenedor, dim, lista, a.espera, por_lote)
        if fallidas:
            err(f"{dim}: {fallidas} áreas no cargaron. No anoto el avance: vuelve a correrlo (lo hecho ya no tarda).")
            continue
        hecho[dim] = objetivo[dim]
        estado.write_text(json.dumps(hecho) + "\n")
        ok(f"{dim}: listo hasta ±{objetivo[dim]}")
    mandar(a.contenedor, ["save hold"])
    time.sleep(5)
    mandar(a.contenedor, ["save resume"])
    ok("Mundo guardado. Ahora, desde la PC: scripts/mapa.sh (baja el mundo y dibuja el mapa).")


if __name__ == "__main__":
    main()
