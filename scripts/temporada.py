#!/usr/bin/env python3
"""temporada.py — lee y valida config/temporada.toml, y dice en qué semana vamos (solo librería estándar).

    python3 scripts/temporada.py      estado: semana actual, qué está abierto, qué sigue y cuándo
                                      (atajo: scripts/zeni.sh temporada)

En qué semana vamos:
  1. Si existe ZC_SEMANA (variable de entorno o línea ZC_SEMANA=N en .env), manda esa.
     En la PC usamos ZC_SEMANA=4 para probar todo junto. En el VPS NO se pone.
  2. Si no, sale de la fecha (hora de CDMX): antes de `inicio` es la 0, y cada lunes sube 1
     hasta la última semana.

scripts/addons.py usa este módulo para saber qué addons cargar.
"""
import os
import sys
import tomllib
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO = RAIZ / "config" / "temporada.toml"

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
DIAS_CORTOS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# Lo que el plugin zenicraft-temporada va a saber hacer. Algo fuera de estas listas = hay que programarlo.
TIPOS_EVENTO = {"concurso", "noche_boss", "invasion", "lluvia_lucky"}
TIPOS_CUENTA = {"romper", "poner", "matar", "comer", "recorrer", "dormir"}
PARA = {"server", "casual", "minero", "constructor"}


def cargar() -> dict:
    return tomllib.loads(ARCHIVO.read_text(encoding="utf-8"))


def zona(t: dict) -> ZoneInfo:
    return ZoneInfo(t["temporada"]["zona"])


def semana_de_addon(t: dict) -> dict[str, int]:
    """{slug: semana en que se abre}. La primera [[semana]] es la 1."""
    return {slug: n for n, s in enumerate(t["semana"], start=1) for slug in s["addons"]}


def semana_por_fecha(t: dict, hoy: date | None = None) -> int:
    hoy = hoy or datetime.now(zona(t)).date()
    dias = (hoy - t["temporada"]["inicio"]).days
    if dias < 0:
        return 0
    return min(dias // 7 + 1, len(t["semana"]))


def _leer_env() -> dict[str, str]:
    """Variables del archivo .env (es de cada máquina y no va en git)."""
    archivo = RAIZ / ".env"
    if not archivo.exists():
        return {}
    pares = {}
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            k, v = linea.split("=", 1)
            pares[k.strip()] = v.strip().strip("'\"")
    return pares


def semana_actual(t: dict) -> tuple[int, str]:
    """(semana, de dónde salió). ZC_SEMANA manda sobre la fecha."""
    forzada = os.environ.get("ZC_SEMANA") or _leer_env().get("ZC_SEMANA")
    if forzada:
        if not forzada.isdigit() or int(forzada) > len(t["semana"]):
            sys.exit(f"[-] ZC_SEMANA={forzada} no es válida: va de 0 a {len(t['semana'])}")
        return int(forzada), "ZC_SEMANA"
    return semana_por_fecha(t), "fecha"


def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def leer_cuando(texto: str) -> tuple[int, int, int]:
    """'miércoles 21:00' → (2, 21, 0). Lanza ValueError si no se entiende."""
    partes = texto.split()
    if len(partes) != 2:
        raise ValueError(f"'{texto}': se esperaba 'día HH:MM' (ej. 'sábado 21:00')")
    dia, hora = _sin_acentos(partes[0].lower()), partes[1]
    if dia not in DIAS:
        raise ValueError(f"'{texto}': '{partes[0]}' no es un día de la semana")
    return DIAS.index(dia), *leer_hora(hora)


def leer_hora(texto: str) -> tuple[int, int]:
    try:
        h, m = (int(x) for x in texto.split(":"))
        if 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except ValueError:
        pass
    raise ValueError(f"'{texto}': hora inválida, se esperaba HH:MM (ej. 21:00)")


def validar(t: dict, catalogo: list[str]) -> list[str]:
    """Revisa que el archivo tenga sentido. Regresa la lista de errores (vacía = todo bien)."""
    errores = []
    tem = t.get("temporada", {})
    for campo in ("numero", "nombre", "inicio", "zona", "cambio_de_semana", "reinicio_diarias"):
        if campo not in tem:
            errores.append(f"[temporada] le falta `{campo}`")
    if errores:
        return errores
    try:
        zona(t)
    except ZoneInfoNotFoundError:
        errores.append(f"[temporada] zona desconocida: {tem['zona']}")
    if not isinstance(tem["inicio"], date) or isinstance(tem["inicio"], datetime):
        errores.append("[temporada] `inicio` debe ser una fecha sin comillas: inicio = 2026-11-09")
    elif tem["inicio"].weekday() != 0:
        errores.append(f"[temporada] `inicio` ({tem['inicio']}) no es lunes; las semanas se abren en lunes")
    for campo, lector in (("cambio_de_semana", leer_cuando), ("reinicio_diarias", leer_hora)):
        try:
            lector(tem[campo])
        except ValueError as e:
            errores.append(f"[temporada] {campo}: {e}")

    semanas = t.get("semana", [])
    if not semanas:
        errores.append("No hay ninguna [[semana]]")
    vistos: dict[str, int] = {}
    for n, s in enumerate(semanas, start=1):
        for campo in ("nombre", "resumen", "anuncio", "addons"):
            if campo not in s:
                errores.append(f"semana {n}: le falta `{campo}`")
        for slug in s.get("addons", []):
            if slug not in catalogo:
                errores.append(f"semana {n}: el addon '{slug}' no está en config/addons.toml")
            if slug in vistos:
                errores.append(f"semana {n}: el addon '{slug}' ya se abre en la semana {vistos[slug]}")
            vistos[slug] = n

    # Borde del mundo: números enteros, el del Nether no más grande que el del mundo, y nunca encoge
    anterior = (0, 0)
    for n, s in enumerate(semanas, start=1):
        mundo, nether = s.get("borde"), s.get("borde_nether")
        if not all(isinstance(v, int) and v > 0 for v in (mundo, nether)):
            errores.append(f"semana {n}: `borde` y `borde_nether` deben ser enteros mayores que 0")
            continue
        if nether > mundo:
            errores.append(f"semana {n}: `borde_nether` ({nether}) es más grande que `borde` ({mundo})")
        if mundo < anterior[0] or nether < anterior[1]:
            errores.append(f"semana {n}: el borde no puede encoger (dejaría bases afuera): "
                           f"venía de ±{anterior[0]} / Nether ±{anterior[1]}")
        anterior = (mundo, nether)

    ids = set()
    for e in t.get("evento", []):
        nombre = e.get("id", "?")
        if nombre in ids:
            errores.append(f"evento '{nombre}': id repetido")
        ids.add(nombre)
        if e.get("tipo") not in TIPOS_EVENTO:
            errores.append(f"evento '{nombre}': tipo '{e.get('tipo')}' no existe ({', '.join(sorted(TIPOS_EVENTO))})")
        if not 1 <= e.get("semana", 0) <= len(semanas):
            errores.append(f"evento '{nombre}': `semana` debe ir de 1 a {len(semanas)}")
        for c in e.get("cuando", []) + ([e["resultados"]] if "resultados" in e else []):
            try:
                leer_cuando(c)
            except ValueError as ex:
                errores.append(f"evento '{nombre}': {ex}")
        for d in e.get("votacion", []):
            if _sin_acentos(d.lower()) not in DIAS:
                errores.append(f"evento '{nombre}': '{d}' no es un día de la semana")

    ids = set()
    for m in t.get("mision", []):
        nombre = m.get("id", "?")
        if nombre in ids:
            errores.append(f"misión '{nombre}': id repetido")
        ids.add(nombre)
        if m.get("para") not in PARA:
            errores.append(f"misión '{nombre}': `para` debe ser uno de {', '.join(sorted(PARA))}")
        if m.get("cuenta") not in TIPOS_CUENTA:
            errores.append(f"misión '{nombre}': cuenta '{m.get('cuenta')}' no existe ({', '.join(sorted(TIPOS_CUENTA))})")
        if m.get("cuenta") in {"romper", "poner", "matar", "comer"} and not m.get("que"):
            errores.append(f"misión '{nombre}': le falta `que` (qué bloques/mobs/comida cuentan)")
        if not isinstance(m.get("cantidad"), int) or m["cantidad"] <= 0:
            errores.append(f"misión '{nombre}': `cantidad` debe ser un número entero mayor que 0")
        if m.get("para") == "server" and not 1 <= m.get("semana", 0) <= len(semanas):
            errores.append(f"misión '{nombre}': las del server necesitan `semana` (1 a {len(semanas)})")
    return errores


def catalogo() -> list[str]:
    datos = tomllib.loads((RAIZ / "config" / "addons.toml").read_text(encoding="utf-8"))
    return [a["slug"] for a in datos["addon"]]


def cargar_validada() -> dict:
    """Carga la temporada y se detiene con la lista de errores si algo no cuadra."""
    try:
        t = cargar()
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"[-] config/temporada.toml no se puede leer: {e}")
    errores = validar(t, catalogo())
    if errores:
        sys.exit("[-] config/temporada.toml tiene errores:\n" + "\n".join(f"    · {e}" for e in errores))
    return t


# ---------------- estado (lo que se imprime) ----------------

def _fecha(d: date) -> str:
    return f"{DIAS_CORTOS[d.weekday()]} {d.day}-{MESES[d.month - 1]}"


def _cuando_real(t: dict, semana: int, texto: str) -> datetime:
    """'sábado 21:00' de la semana N → fecha y hora exactas en CDMX."""
    dia, h, m = leer_cuando(texto)
    d = t["temporada"]["inicio"] + timedelta(weeks=semana - 1, days=dia)
    return datetime(d.year, d.month, d.day, h, m, tzinfo=zona(t))


def estado() -> None:
    t = cargar_validada()
    tem, semanas = t["temporada"], t["semana"]
    actual, origen = semana_actual(t)
    por_fecha = semana_por_fecha(t)
    print(f"{tem['nombre']} · {len(semanas)} semanas · arranca el {_fecha(tem['inicio'])} {tem['inicio'].year}")
    if origen == "ZC_SEMANA":
        print(f"Semana actual: {actual}  (forzada con ZC_SEMANA; por fecha sería la {por_fecha})")
    else:
        print(f"Semana actual: {actual}  (por fecha, hora de CDMX)")

    print()
    for n, s in enumerate(semanas, start=1):
        marca = "[abierta]" if n <= actual else "         "
        lunes = tem["inicio"] + timedelta(weeks=n - 1)
        print(f"  {marca} {n}. {s['nombre']:<14} desde el {_fecha(lunes):<10} {len(s['addons']):>2} addons"
              f"  borde ±{s['borde']} (Nether ±{s['borde_nether']})")

    fuera = [slug for slug in catalogo() if slug not in semana_de_addon(t)]
    if fuera:
        print(f"\n  En el catálogo pero en ninguna semana (no se cargan): {', '.join(fuera)}")

    print("\nEventos (hora CDMX → hora de esta máquina):")
    for e in t.get("evento", []):
        horas = []
        for c in e.get("cuando", []) + ([e["resultados"]] if "resultados" in e else []):
            real = _cuando_real(t, e["semana"], c)
            # astimezone() sin argumento = zona de esta máquina, con su horario de verano/invierno de ESA fecha
            horas.append(f"{_fecha(real.date())} {real:%H:%M} → {real.astimezone():%H:%M %Z}")
        print(f"  sem {e['semana']}  {e['id']:<22} {e['tipo']:<12} {' | '.join(horas)}")

    cuantas: dict[str, int] = {}
    for m in t.get("mision", []):
        cuantas[m["para"]] = cuantas.get(m["para"], 0) + 1
    print("\nMisiones: " + ", ".join(f"{n} {p}" for p, n in sorted(cuantas.items())))
    print("\n(eventos y misiones los va a correr el plugin zenicraft-temporada, todavía por construir)")


if __name__ == "__main__":
    estado()
