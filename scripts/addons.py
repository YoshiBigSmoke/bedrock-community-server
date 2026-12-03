#!/usr/bin/env python3
"""addons.py — administra los addons de terceros de ProyectinesCraft (solo librería estándar).

    python3 scripts/addons.py                       baja lo que falte, verifica, extrae y valida la temporada
    python3 scripts/addons.py instalar DIR MUNDO    copia nuestros packs + los addons de las semanas ya abiertas
                                                    a DIR/{behavior,resource}_packs y escribe en MUNDO qué packs
                                                    tiene activos (lo llama scripts/zeni.sh al arrancar)

Fuentes de verdad: config/addons.toml (QUÉ addons hay) y config/temporada.toml (CUÁNDO se abre cada uno).
Descargas: CDN oficial de CurseForge (forgecdn), verificando que el tamaño coincida con el que reporta CurseForge.
"""
import hashlib
import io
import json
import re
import shutil
import sys
import tomllib
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import temporada

RAIZ = Path(__file__).resolve().parent.parent
TERCEROS = RAIZ / "packs" / "terceros"
DESCARGAS = TERCEROS / "_descargas"
PARCHES = RAIZ / "parches"  # modificaciones nuestras a addons de terceros (van en git)
# Nuestros packs — prioridad más alta. zenicraft_rp (texturas + rocola) lo genera scripts/rocola.py:
# aquí solo se instalan los que tengan manifest.json.
NUESTROS = [RAIZ / "packs" / "zenicraft_bp", RAIZ / "packs" / "zenicraft_rp"]
PREFIJO = "zc_"  # carpetas que este script maneja dentro del server (para poder limpiarlas)
MARCA_SEMANA = "zc_semana_max"  # en el server: la semana más alta que se ha instalado ahí (no se regresa)
UA = {"User-Agent": "ProyectinesCraft-addons/1.0"}


def leer_json(texto: str):
    """Los manifest a veces traen comentarios // y comas de más: JSON 'relajado'."""
    texto = re.sub(r"(?m)^\s*//.*$", "", texto)
    texto = re.sub(r"/\*.*?\*/", "", texto, flags=re.S)
    texto = re.sub(r",(\s*[}\]])", r"\1", texto)
    return json.loads(texto)


def manifest(carpeta: Path) -> dict:
    return leer_json((carpeta / "manifest.json").read_text(encoding="utf-8-sig"))


def es_resource_pack(m: dict) -> bool:
    return any(mod.get("type") == "resources" for mod in m.get("modules", []))


def cargar_lista() -> list[dict]:
    return tomllib.loads((RAIZ / "config" / "addons.toml").read_text(encoding="utf-8"))["addon"]


def ids_de(addon: dict) -> list[int]:
    """`file_id` es un número, o una lista si el autor sube el behavior y el resource pack por separado."""
    f = addon["file_id"]
    return f if isinstance(f, list) else [f]


# ---------------- descarga ----------------

def info_archivo(slug: str, file_id: int) -> dict:
    with urllib.request.urlopen(urllib.request.Request(
            f"https://api.cfwidget.com/minecraft-bedrock/addons/{slug}", headers=UA), timeout=30) as r:
        datos = json.load(r)
    for f in datos.get("files", []):
        if f["id"] == file_id:
            return f
    sys.exit(f"[-] {slug}: el file_id {file_id} no aparece en CurseForge")


def descargar(slug: str, fid: int) -> Path:
    destino = DESCARGAS / f"{slug}-{fid}.mcaddon"
    if destino.exists():
        return destino
    f = info_archivo(slug, fid)
    url = f"https://mediafilez.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{urllib.parse.quote(f['name'])}"
    print(f"[~] bajando {f['name']} ({f['filesize'] / 1e6:.1f} MB)")
    tmp = destino.with_suffix(".parcial")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r, open(tmp, "wb") as out:
        shutil.copyfileobj(r, out)
    if tmp.stat().st_size != f["filesize"]:
        tmp.unlink()
        sys.exit(f"[-] {slug}: el tamaño no coincide con CurseForge, descarga descartada")
    tmp.rename(destino)
    return destino


# ---------------- extracción ----------------

def packs_en_zip(z: zipfile.ZipFile):
    """Genera (zip, carpeta_base) por cada manifest.json, entrando a .mcpack anidados."""
    for n in z.namelist():
        if n.lower().endswith((".mcpack", ".zip")) and "__MACOSX" not in n:
            yield from packs_en_zip(zipfile.ZipFile(io.BytesIO(z.read(n))))
    for n in z.namelist():
        if n.endswith("manifest.json") and "__MACOSX" not in n and n.count("/") <= 3:
            yield z, n[: -len("manifest.json")]


def huella_parche(slug: str) -> str:
    """Hash del parche: si el parche cambia, el addon se vuelve a extraer y parchear."""
    d = PARCHES / slug
    if not d.exists():
        return ""
    h = hashlib.sha256()
    for f in sorted(d.rglob("*")):
        if f.is_file():
            h.update(str(f.relative_to(d)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:12]


def aplicar_parche(addon: dict, destino: Path) -> None:
    """Aplica parches/<slug>/: reemplazos EXACTOS (cada texto debe aparecer 1 sola vez) + archivos nuevos."""
    d = PARCHES / addon["slug"]
    if not d.exists():
        return
    bps = [p for p in destino.iterdir() if p.name.startswith("bp_")]
    if len(bps) != 1:
        sys.exit(f"[-] parche {addon['slug']}: esperaba 1 behavior pack y hay {len(bps)}")
    bp = bps[0]
    meta = json.loads((d / "reemplazos.json").read_text(encoding="utf-8"))
    for r in meta["reemplazos"]:
        f = bp / r["archivo"]
        texto = f.read_text(encoding="utf-8")
        n = texto.count(r["buscar"])
        if n != 1:
            sys.exit(f"[-] parche {addon['slug']}: el texto a reemplazar aparece {n} veces en {r['archivo']}\n"
                     f"    (¿el addon cambió de versión? hay que revisar el parche)\n    {r['buscar'][:80]!r}")
        f.write_text(texto.replace(r["buscar"], r["reemplazar"]), encoding="utf-8")
    if (d / "agregar").exists():
        shutil.copytree(d / "agregar", bp, dirs_exist_ok=True)
    print(f"[+] parche aplicado a {addon['slug']}: {len(meta['reemplazos'])} reemplazos")


def extraer(addon: dict, archivos: list[Path]) -> None:
    destino = TERCEROS / addon["slug"]
    marca = destino / ".file_id"
    version = f"{'+'.join(map(str, ids_de(addon)))}:{huella_parche(addon['slug'])}"
    if marca.exists() and marca.read_text().strip() == version:
        return  # ya está extraída (y parcheada) esta versión exacta
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    vistos = set()
    zips = [zipfile.ZipFile(a) for a in archivos]
    for z, base in (par for zz in zips for par in packs_en_zip(zz)):
        m = leer_json(z.read(base + "manifest.json").decode("utf-8-sig"))
        uuid = m["header"]["uuid"]
        if uuid in vistos:
            continue  # algunos .mcaddon traen el mismo pack dos veces
        vistos.add(uuid)
        sub = destino / (("rp_" if es_resource_pack(m) else "bp_") + uuid[:8])
        for n in z.namelist():
            if not n.startswith(base) or n.endswith("/") or "__MACOSX" in n:
                continue
            rel = n[len(base):]
            ruta = (sub / rel).resolve()
            if not str(ruta).startswith(str(sub.resolve())):  # protección "zip slip": nada fuera de la carpeta
                sys.exit(f"[-] {addon['slug']}: ruta peligrosa en el zip: {n}")
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_bytes(z.read(n))
    aplicar_parche(addon, destino)
    marca.write_text(version)
    print(f"[+] extraído {addon['slug']}: {', '.join(p.name for p in sorted(destino.iterdir()) if p.is_dir())}")


# ---------------- activar en el mundo ----------------

def packs_activos(semana: int) -> list[Path]:
    """Nuestros packs primero (más prioridad) y luego los addons de las semanas <= `semana`,
    en el orden del catálogo (addons.toml)."""
    carpetas = [p for p in NUESTROS if (p / "manifest.json").exists()]
    abre = temporada.semana_de_addon(temporada.cargar_validada())
    for a in cargar_lista():
        if abre.get(a["slug"], 99) <= semana:  # 99 = no está en ninguna semana → nunca se carga
            d = TERCEROS / a["slug"]
            if not d.exists():
                sys.exit(f"[-] {a['slug']} toca en la semana {abre[a['slug']]} pero no está descargado:"
                         " corre python3 scripts/addons.py")
            carpetas += sorted(p for p in d.iterdir() if (p / "manifest.json").exists())
    return carpetas


def escribir_listas(carpetas: list[Path], dir_mundo: Path) -> None:
    """world_{behavior,resource}_packs.json: qué packs tiene prendidos el mundo (viven DENTRO del mundo)."""
    bp, rp = [], []
    for carpeta in carpetas:
        m = manifest(carpeta)
        entrada = {"pack_id": m["header"]["uuid"], "version": m["header"]["version"]}
        (rp if es_resource_pack(m) else bp).append(entrada)
    dir_mundo.mkdir(parents=True, exist_ok=True)
    for nombre, lista in (("world_behavior_packs.json", bp), ("world_resource_packs.json", rp)):
        (dir_mundo / nombre).write_text(json.dumps(lista, indent=2) + "\n")
    print(f"[+] mundo: {len(bp)} behavior packs + {len(rp)} resource packs activos")


def semana_sin_regresar(dir_server: Path, semana: int, origen: str) -> tuple[int, str]:
    """Regla de oro: nunca regresar de semana (los addons ya usados dejarían bloques "desconocidos").
    Si la fecha (o ZC_SEMANA) da una semana MENOR a la más alta que ya tuvo este server, se queda en
    esa en vez de negarse a arrancar: así un reinicio nunca falla por esto (p. ej. el VPS abrió la
    semana 1 antes de tiempo y la fecha todavía da la 0). ¿Mundo nuevo a propósito? Borra la marca."""
    marca = dir_server / MARCA_SEMANA
    maxima = int(marca.read_text().strip()) if marca.exists() else 0
    if semana < maxima:
        print(f"[!] Por {origen} tocaría la semana {semana}, pero este server ya llegó a la {maxima}:"
              f" se queda en la {maxima} (nunca se regresa; mundo nuevo a propósito → borra {marca})")
        return maxima, f"{origen}, sin regresar"
    return semana, origen


def instalar(dir_server: Path, dir_mundo: Path) -> None:
    """Copia los packs de las semanas abiertas al server y los prende en el mundo.
    Solo toca carpetas zc_* (las de vanilla no se tocan)."""
    t = temporada.cargar_validada()
    semana, origen = temporada.semana_actual(t)
    dir_server.mkdir(parents=True, exist_ok=True)
    semana, origen = semana_sin_regresar(dir_server, semana, origen)
    carpetas = packs_activos(semana)
    print(f"[~] temporada: semana {semana} (por {origen})")
    for tipo in ("behavior_packs", "resource_packs"):
        base = dir_server / tipo
        base.mkdir(parents=True, exist_ok=True)
        for viejo in base.glob(PREFIJO + "*"):
            shutil.rmtree(viejo)
    n = 0
    for carpeta in carpetas:
        tipo = "resource_packs" if es_resource_pack(manifest(carpeta)) else "behavior_packs"
        # terceros: zc_<slug>_<bp|rp>_<uuid8>   nuestros: zc_<carpeta>
        nombre = PREFIJO + (f"{carpeta.parent.name}_{carpeta.name}" if TERCEROS in carpeta.parents else carpeta.name)
        shutil.copytree(carpeta, dir_server / tipo / nombre)
        n += 1
    print(f"[+] {n} packs copiados a {dir_server}")
    escribir_listas(carpetas, dir_mundo)
    marca = dir_server / MARCA_SEMANA  # se anota hasta el final: solo si todo salió bien
    if semana > (int(marca.read_text().strip()) if marca.exists() else 0):
        marca.write_text(f"{semana}\n")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "instalar":
        instalar(Path(sys.argv[2]), Path(sys.argv[3]))
        return
    if len(sys.argv) != 1:
        sys.exit(__doc__)
    t = temporada.cargar_validada()  # primero validar: si la temporada está mal, ni descargamos
    DESCARGAS.mkdir(parents=True, exist_ok=True)
    for a in cargar_lista():
        extraer(a, [descargar(a["slug"], fid) for fid in ids_de(a)])
    semana, origen = temporada.semana_actual(t)
    print(f"[+] {len(cargar_lista())} addons listos. Temporada: semana {semana} (por {origen});"
          f" detalle con scripts/zeni.sh temporada")


if __name__ == "__main__":
    main()
