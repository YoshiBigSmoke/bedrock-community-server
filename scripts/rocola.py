#!/usr/bin/env python3
"""rocola.py — arma el resource pack de ProyectinesCraft (packs/zenicraft_rp): las texturas fijas de
packs/zenicraft_rp_base/ (lucky block...) + las canciones de la rocola (config/rocola.toml).

    python3 scripts/rocola.py      (lo llama scripts/zeni.sh en la PC al arrancar/reiniciar)
    python3 scripts/rocola.py agregar <archivo> "Título" "Quién la pidió"
                                   copia la canción a musica/ y la anota en config/rocola.toml
    python3 scripts/rocola.py importar ["Quién la pidió"]
                                   agrega TODO lo que haya en musica/nuevas/ (el buzón): el título
                                   sale del nombre del archivo y el archivo se mueve a musica/
    python3 scripts/rocola.py bajar <link> [<link>...] [--quien "Quién"]
                                   baja el audio de cada link con yt-dlp al buzón y lo importa
    (después de agregar: scripts/zeni.sh reiniciar)

Por cada [[cancion]] convierte musica/<archivo> a .ogg MONO con ffmpeg (en Bedrock solo los
sonidos mono se oyen "desde un lugar": estéreo sonaría igual en todo el mapa) y escribe
sounds/sound_definitions.json con un sonido `zenicraft.rocola.<id>` por canción.

El pack se GENERA: no va en git (musica/ tampoco: canciones con derechos de autor). Lo fijo
(texturas, blocks.json) SÍ va en git, en packs/zenicraft_rp_base/: se copia tal cual al pack.
deploy.sh lo sube ya armado, así el VPS no necesita ffmpeg.

Ojo con el caché de los cels: Bedrock guarda los packs por uuid + versión. Si cambian las
canciones (o una textura) y la versión no, los cels NO bajan lo nuevo. Por eso la versión sale de
una huella del contenido: cambia sola cuando cambia cualquier archivo.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tomllib
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CATALOGO = RAIZ / "config" / "rocola.toml"
MUSICA = RAIZ / "musica"
BUZON = MUSICA / "nuevas"  # aquí se dejan las canciones bajadas; `importar` las agrega todas
# Lo que ffmpeg sabe leer y suele salir de un programa de descargas (de los videos solo se usa el audio)
EXTENSIONES = {".mp3", ".m4a", ".ogg", ".opus", ".webm", ".wav", ".flac", ".aac", ".mp4", ".mkv"}
PACK = RAIZ / "packs" / "zenicraft_rp"
BASE = RAIZ / "packs" / "zenicraft_rp_base"  # lo fijo del pack (en git): se copia tal cual
SONIDOS = PACK / "sounds" / "rocola"
# Fijos para siempre: si cambian, Bedrock lo toma como otro pack
UUID_PACK = "69d058dc-4fa9-4049-8d62-0d485a8ef34d"
UUID_MODULO = "e621e70c-ffdf-4711-a306-ad6f142ff154"
ID_VALIDO = re.compile(r"^[a-z0-9_]+$")
# Desde qué distancia ya no se oye (bloques). El plugin solo se la manda a quien está así de cerca.
DISTANCIA = 40.0


def cargar() -> list[dict]:
    canciones = tomllib.loads(CATALOGO.read_text(encoding="utf-8")).get("cancion", [])
    vistos = set()
    for c in canciones:
        for campo in ("id", "titulo", "archivo", "quien"):
            if not str(c.get(campo, "")).strip():
                sys.exit(f"[-] rocola.toml: a una canción le falta `{campo}`: {c}")
        if not ID_VALIDO.match(c["id"]):
            sys.exit(f"[-] rocola.toml: id inválido {c['id']!r} (solo minúsculas, números y _)")
        if c["id"] in vistos:
            sys.exit(f"[-] rocola.toml: el id {c['id']!r} está repetido")
        vistos.add(c["id"])
        if not (MUSICA / c["archivo"]).is_file():
            sys.exit(f"[-] rocola.toml: no encuentro musica/{c['archivo']} (canción {c['id']!r})")
    return canciones


def convertir(c: dict) -> Path:
    origen, destino = MUSICA / c["archivo"], SONIDOS / f"{c['id']}.ogg"
    if destino.exists() and destino.stat().st_mtime >= origen.stat().st_mtime:
        return destino  # ya convertida y el original no cambió
    print(f"[~] convirtiendo {c['archivo']} → {destino.name}")
    # -ac 1 = mono · -q:a 3 ≈ 80 kbps (≈ 2 MB por 3 min): suena bien en una bocina de bloque
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(origen), "-vn", "-ac", "1",
                        "-ar", "44100", "-c:a", "libvorbis", "-q:a", "3", str(destino)])
    if r.returncode != 0:
        destino.unlink(missing_ok=True)
        sys.exit(f"[-] ffmpeg no pudo convertir musica/{c['archivo']}")
    return destino


def titulo_de(archivo: Path) -> str:
    """Un título presentable desde el nombre del archivo que deja un programa de descargas:
    'Artista - Canción (Official Video) [dQw4w9WgXcQ].mp4' → 'Artista - Canción'."""
    t = re.sub(r"\s*\[[A-Za-z0-9_-]{11}\]$", "", archivo.stem)  # el id del video al final
    # yt-dlp cambia " y | por letras de "ancho completo" (＂ ｜) porque no van en nombres de archivo: las regresamos
    t = unicodedata.normalize("NFKC", t)
    basura = r"(official|oficial|video|audio|lyric|letra|visualizer|hd|4k|full|song|superhit)"
    t = re.sub(r"\s*[\(\[][^\)\]]*" + basura + r"[^\)\]]*[\)\]]", "", t, flags=re.I)
    # 'Canción | Artista | Full Video' → 'Canción - Artista' (fuera los pedazos que solo son relleno)
    t = " - ".join(s.strip() for s in t.split("|") if s.strip() and not re.search(basura, s, re.I))
    t = re.sub(r"[_\s]+", " ", t).strip(" -")
    return t[:60] or archivo.stem


def importar(quien: str) -> None:
    BUZON.mkdir(parents=True, exist_ok=True)
    archivos = sorted(p for p in BUZON.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONES)
    if not archivos:
        sys.exit(f"[-] El buzón está vacío: deja las canciones en {BUZON}")
    for a in archivos:
        agregar(str(a), titulo_de(a), quien, mover=True)
    print(f"[+] {len(archivos)} canciones agregadas. Si un título quedó feo, corrígelo en config/rocola.toml")


def bajar(links: list[str], quien: str) -> None:
    if shutil.which("yt-dlp") is None:
        sys.exit("[-] Falta yt-dlp (sudo pacman -S yt-dlp)")
    BUZON.mkdir(parents=True, exist_ok=True)
    for link in links:
        print(f"[~] bajando {link}")
        # bestaudio: el audio tal cual viene (opus/m4a); convertirlo a mp3 antes del .ogg perdería calidad dos veces
        r = subprocess.run(["yt-dlp", "--no-playlist", "--quiet", "--no-warnings", "-f", "bestaudio",
                            "-o", str(BUZON / "%(title)s [%(id)s].%(ext)s"), link])
        if r.returncode != 0:
            sys.exit(f"[-] No pude bajar {link} (lo que ya se bajó sigue en el buzón)")
    importar(quien)


def agregar(archivo: str, titulo: str, quien: str, mover: bool = False) -> None:
    origen = Path(archivo).expanduser()
    if not origen.is_file():
        sys.exit(f"[-] No encuentro {origen}")
    # id = el título sin acentos, en minúsculas y con _ ("Las Mañanitas" → "las_mananitas")
    base = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_")
    if len(base) > 32:  # corto, y sin dejar palabras a la mitad
        base = base[:33].rsplit("_", 1)[0]
    base = base or "cancion"
    ids = {c["id"] for c in cargar()}
    id_, n = base, 2
    while id_ in ids:  # dos canciones con el mismo título: las_mananitas_2
        id_, n = f"{base}_{n}", n + 1
    MUSICA.mkdir(exist_ok=True)
    destino = MUSICA / f"{id_}{origen.suffix.lower()}"
    (shutil.move if mover else shutil.copy2)(origen, destino)  # del buzón se MUEVE: no se agrega dos veces
    # json.dumps escapa comillas y \ igual que los strings de TOML
    texto = "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n"
                    for k, v in (("id", id_), ("titulo", titulo), ("archivo", destino.name), ("quien", quien)))
    with CATALOGO.open("a", encoding="utf-8") as f:
        f.write(f"\n[[cancion]]\n{texto}")
    cargar()  # que el catálogo siga siendo válido
    print(f"[+] '{titulo}' agregada como {id_} (musica/{destino.name})")


def main():
    if len(sys.argv) == 5 and sys.argv[1] == "agregar":
        agregar(*sys.argv[2:])
        print("    Para que suene en el server: scripts/zeni.sh reiniciar")
        return
    if len(sys.argv) in (2, 3) and sys.argv[1] == "importar":
        importar(sys.argv[2] if len(sys.argv) == 3 else "Fernando")
        print("    Para que suenen en el server: scripts/zeni.sh reiniciar")
        return
    if len(sys.argv) >= 3 and sys.argv[1] == "bajar":
        args, quien = sys.argv[2:], "Fernando"
        if "--quien" in args:
            i = args.index("--quien")
            quien, args = args[i + 1], args[:i] + args[i + 2:]
        bajar(args, quien)
        print("    Para que suenen en el server: scripts/zeni.sh reiniciar")
        return
    if len(sys.argv) != 1:
        sys.exit(__doc__)
    if MUSICA.is_dir():
        canciones = cargar()
    else:
        # Un clon nuevo del repo (musica/ no va en git): el pack sale solo con las texturas
        print("[!] rocola: no hay carpeta musica/, armo el pack sin canciones")
        canciones = []
    if canciones and shutil.which("ffmpeg") is None:
        sys.exit("[-] Falta ffmpeg (sudo pacman -S ffmpeg)")

    # 1) Lo fijo: se borra todo lo del pack MENOS los .ogg ya convertidos (convertir tarda) y se
    #    copia otra vez la base. Así una textura que se quitó de la base también se quita del pack.
    PACK.mkdir(parents=True, exist_ok=True)
    for cosa in PACK.iterdir():
        if cosa.name != "sounds":
            shutil.rmtree(cosa) if cosa.is_dir() else cosa.unlink()
    (PACK / "sounds" / "sound_definitions.json").unlink(missing_ok=True)
    shutil.copytree(BASE, PACK, dirs_exist_ok=True)

    # 2) Las canciones
    SONIDOS.mkdir(parents=True, exist_ok=True)
    oggs = [convertir(c) for c in canciones]
    for viejo in SONIDOS.glob("*.ogg"):  # canciones que ya no están en el catálogo
        if viejo not in oggs:
            viejo.unlink()
    if canciones:
        definiciones = {"format_version": "1.14.0", "sound_definitions": {
            f"zenicraft.rocola.{c['id']}": {
                "category": "record",  # la controla la barra de "Música de bloques" de cada quien
                "max_distance": DISTANCIA,
                # stream: se va leyendo mientras suena, en vez de cargar la canción entera a la memoria
                "sounds": [{"name": f"sounds/rocola/{c['id']}", "stream": True, "load_on_low_memory": True}],
            } for c in canciones}}
        (PACK / "sounds" / "sound_definitions.json").write_text(json.dumps(definiciones, indent=2),
                                                                encoding="utf-8")

    # 3) La versión: huella de TODO lo que hay en el pack (texturas y canciones), en orden fijo
    huella = hashlib.sha256()
    for archivo in sorted(p for p in PACK.rglob("*") if p.is_file() and p.name != "manifest.json"):
        huella.update(archivo.relative_to(PACK).as_posix().encode())
        huella.update(archivo.read_bytes())
    # Cambia sola cuando cambia cualquier archivo. OJO: Bedrock guarda cada número de la versión en
    # 16 bits (máximo 65535): con más (antes usábamos 7 dígitos hex) el server NO reconoce el pack
    # ("Configured pack ... was not found and was ignored") y nadie lo baja. 4 dígitos hex = 0..65535.
    version = [1, 0, int(huella.hexdigest()[:4], 16)]
    manifest = {"format_version": 2, "header": {
        "name": "ProyectinesCraft", "description": f"Texturas + {len(canciones)} canciones de la rocola",
        "uuid": UUID_PACK, "version": version, "min_engine_version": [1, 21, 0]},
        "modules": [{"type": "resources", "uuid": UUID_MODULO, "version": version}]}
    (PACK / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    mb = sum(o.stat().st_size for o in oggs) / 1e6
    print(f"[+] resource pack: texturas + {len(canciones)} canciones, {mb:.1f} MB (versión {version[2]})")


if __name__ == "__main__":
    main()
