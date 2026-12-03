#!/usr/bin/env python3
"""taller.py — revisa y limpia planos de granjas (.mcstructure) para el Taller.

Uso (con el venv de herramientas):
    .venv/bin/python scripts/taller.py ver <plano.mcstructure>
    .venv/bin/python scripts/taller.py limpiar <origen.mcstructure> <slug>
    .venv/bin/python scripts/taller.py resumenes                 # <slug>.json de todos (los lee el plugin)
    .venv/bin/python scripts/taller.py redstone <slug> x y z     # los /setblock para reponer su redstone

`ver`     tamaño, bloques, mobs y AVISOS: cofres con cosas, bloques valiosos o de admin, nombres viejos.
`limpiar` deja el plano listo para construirse en el server y lo guarda en
          packs/zenicraft_bp/structures/taller/<slug>.mcstructure (se carga como `taller:<slug>`):
          - vacía cofres, tolvas, hornos, dispensadores... (un plano bajado de internet trae lo que el
            autor tenía guardado: el primero traía 36 de hierro; cada granja construida lo regalaría)
          - quita lo que no es parte de la granja: orbes de XP, items tirados, tridentes lanzados, flechas,
            phantoms (los tridentes del autor no dan XP: hay que lanzar los propios)
          - cambia por aire los bloques de admin (structure_block, command_block, jigsaw)
          Los bloques valiosos (netherita, diamante...) solo se AVISAN: a veces son parte de la granja
          (contadores, decoración) y se cambian a mano por algo equivalente.

Los planos son de sus autores (licencias "todos los derechos reservados"): la carpeta taller/ no va en git.
Por qué se prueban en el server local antes de ofrecerlos: el primero (1.18) traía letreros sosteniendo
la lava que en la 1.26 se caen, y la granja no sirvió.
"""
import json
import sys
import zlib
from collections import Counter
from pathlib import Path

import amulet_nbt as nbt

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "packs/zenicraft_bp/structures/taller"

ALMACEN = {"Chest", "Barrel", "ShulkerBox", "EnderChest"}  # `id` del block entity
ENTIDADES_FUERA = {"minecraft:xp_orb", "minecraft:item", "minecraft:thrown_trident", "minecraft:arrow",
                   "minecraft:phantom", "minecraft:fireworks_rocket", "minecraft:snowball", "minecraft:egg"}
ADMIN = {"minecraft:structure_block", "minecraft:command_block", "minecraft:repeating_command_block",
         "minecraft:chain_command_block", "minecraft:jigsaw", "minecraft:structure_void"}
VALIOSOS = {"minecraft:netherite_block", "minecraft:diamond_block", "minecraft:emerald_block",
            "minecraft:gold_block", "minecraft:iron_block", "minecraft:beacon", "minecraft:ancient_debris",
            "minecraft:lapis_block", "minecraft:enchanting_table", "minecraft:conduit", "minecraft:dragon_egg"}
# Nombres de antes del "aplanado" de Bedrock: si un plano los trae es viejo (y puede romperse en la 1.26)
VIEJOS = {"minecraft:stonebrick", "minecraft:wall_sign", "minecraft:standing_sign", "minecraft:stone_block_slab",
          "minecraft:grass", "minecraft:leaves", "minecraft:log", "minecraft:planks", "minecraft:wool",
          "minecraft:red_flower", "minecraft:double_stone_block_slab", "minecraft:concrete"}


def cargar(ruta: Path) -> nbt.NamedTag:
    datos = ruta.read_bytes()
    if datos[:1] == b"\x78":  # zlib (formato nuevo de la 26.60)
        datos = zlib.decompress(datos)
    return nbt.load(datos, little_endian=True)


def ver(ruta: Path) -> None:
    raiz = cargar(ruta).compound
    tam = [int(v) for v in raiz["size"]]
    s = raiz["structure"]
    pal = s["palette"]["default"]["block_palette"]
    cuenta = Counter(str(pal[int(i)]["name"]) for i in s["block_indices"][0] if int(i) >= 0)
    cuenta.pop("minecraft:air", None)
    print(f"{ruta.name}: {tam[0]}×{tam[1]}×{tam[2]} · {sum(cuenta.values())} bloques")
    for nombre, n in cuenta.most_common(25):
        print(f"  {n:6d}  {nombre}")
    mobs = Counter(str(e["identifier"]) for e in s.get("entities", []))
    print("  mobs/entidades:", dict(mobs) or "ninguno")
    avisos = []
    for i, v in s["palette"]["default"].get("block_position_data", {}).items():
        be = v.get("block_entity_data")
        if be is not None and len(be.get("Items", [])):
            cosas = Counter()
            for it in be["Items"]:
                cosas[str(it["Name"])] += int(it["Count"])
            avisos.append(f"{be['id']} con cosas: {dict(cosas)}")
    avisos += [f"bloque valioso: {n} ×{cuenta[n]}" for n in VALIOSOS if n in cuenta]
    avisos += [f"bloque de admin: {n} ×{cuenta[n]}" for n in ADMIN if n in cuenta]
    avisos += [f"entidad que sobra: {n} ×{mobs[n]}" for n in ENTIDADES_FUERA if n in mobs]
    viejos = [n for n in VIEJOS if n in cuenta]
    if viejos:
        avisos.append(f"nombres VIEJOS (plano de antes de la 1.21, probar con cuidado): {viejos}")
    for a in avisos:
        print("  [!]", a)


def limpiar(origen: Path, slug: str) -> Path:
    plano = cargar(origen)
    s = plano.compound["structure"]
    datos = s["palette"]["default"]
    pal = datos["block_palette"]
    # Cofres y compañía, vacíos. Pero NO los filtros: en Bedrock un clasificador es una tolva con "41 del
    # item + 4 de relleno", y los dispensadores a veces traen 1 cubeta que es parte del mecanismo. Regla:
    # el almacenaje (cofre, barril, shulker) siempre se vacía; tolvas/dispensadores/soltadores/crafters
    # solo si traen más de un stack (eso ya es botín o munición regalada: 576 de polvo de hueso).
    vaciados = 0
    for v in datos.get("block_position_data", {}).values():
        be = v.get("block_entity_data")
        if be is None or "Items" not in be or not len(be["Items"]):
            continue
        almacen = str(be["id"]) in ALMACEN
        if almacen or sum(int(it["Count"]) for it in be["Items"]) > 64:
            be["Items"] = nbt.ListTag([], 10)
            vaciados += 1
    # Entidades que no son parte de la granja
    antes = len(s["entities"])
    s["entities"] = nbt.ListTag([e for e in s["entities"] if str(e["identifier"]) not in ENTIDADES_FUERA], 10)
    # Bloques de admin → aire
    admin = {i for i, b in enumerate(pal) if str(b["name"]) in ADMIN}
    cambiados = 0
    if admin:
        aire = next((i for i, b in enumerate(pal) if str(b["name"]) == "minecraft:air"), None)
        if aire is None:
            pal.append(nbt.CompoundTag({"name": nbt.StringTag("minecraft:air"),
                                        "states": nbt.CompoundTag(), "version": pal[0]["version"]}))
            aire = len(pal) - 1
        capa = s["block_indices"][0]
        for k in range(len(capa)):
            if int(capa[k]) in admin:
                capa[k] = nbt.IntTag(aire)
                datos.get("block_position_data", nbt.CompoundTag()).pop(str(k), None)
                cambiados += 1
    DESTINO.mkdir(parents=True, exist_ok=True)
    destino = DESTINO / f"{slug}.mcstructure"
    plano.save_to(str(destino), compressed=False, little_endian=True)
    print(f"[+] {destino.relative_to(RAIZ)} (taller:{slug}): {vaciados} contenedores vaciados, "
          f"{antes - len(s['entities'])} entidades quitadas, {cambiados} bloques de admin → aire")
    return destino


# Redstone que guarda su estado (prendido/apagado, fuerza de la señal) y que /structure load NO recalcula:
# la granja queda congelada como estaba en el mundo del autor (29-oct: las tolvas finales de los
# clasificadores se quedaban bloqueadas y nada llegaba a los cofres). Se quita y se vuelve a poner "en
# limpio" con /setblock (que sí avisa a los vecinos, como si la pusiera un jugador) y el juego la recalcula.
REDSTONE_LIMPIA = {
    "redstone_torch": "redstone_torch", "unlit_redstone_torch": "redstone_torch",
    "powered_repeater": "unpowered_repeater", "unpowered_repeater": "unpowered_repeater",
    "powered_comparator": "unpowered_comparator", "unpowered_comparator": "unpowered_comparator",
    "redstone_wire": "redstone_wire",
}


def _estado(k: str, v) -> str:
    if k in ("redstone_signal",):
        return f'"{k}"=0'
    if k in ("output_lit_bit", "output_subtract_bit", "powered_bit"):
        return f'"{k}"=false' if k != "output_subtract_bit" else f'"{k}"={"true" if v else "false"}'
    if isinstance(v, str):
        return f'"{k}"="{v}"'
    return f'"{k}"={v}'


def resumen(slug: str) -> dict:
    """Tamaño + la redstone a reponer (posición relativa y bloque "en limpio"). Lo lee el plugin del Taller."""
    raiz = cargar(DESTINO / f"{slug}.mcstructure").compound
    tam = [int(v) for v in raiz["size"]]
    s = raiz["structure"]
    pal = s["palette"]["default"]["block_palette"]
    redstone = []
    for i, v in enumerate(s["block_indices"][0]):
        v = int(v)
        if v < 0:
            continue
        nombre = str(pal[v]["name"]).replace("minecraft:", "")
        if nombre not in REDSTONE_LIMPIA:
            continue
        x, resto = divmod(i, tam[1] * tam[2])
        y, z = divmod(resto, tam[2])
        estados = ",".join(_estado(k, t.py_data) for k, t in pal[v]["states"].items())
        redstone.append([x, y, z, f"{REDSTONE_LIMPIA[nombre]} [{estados}]"])
    return {"tamano": tam, "redstone": redstone}


def escribir_resumen(slug: str) -> Path:
    """<slug>.json junto al plano: viaja con el behavior pack y el plugin lo lee del server."""
    destino = DESTINO / f"{slug}.json"
    destino.write_text(json.dumps(resumen(slug), ensure_ascii=False), encoding="utf-8")
    return destino


def comandos_redstone(slug: str, ox: int, oy: int, oz: int) -> list[str]:
    """Los /setblock para quitar y volver a poner en limpio la redstone de una granja ya construida."""
    r = resumen(slug)["redstone"]
    return ([f"setblock {ox + x} {oy + y} {oz + z} air" for x, y, z, _ in r]
            + [f"setblock {ox + x} {oy + y} {oz + z} {b}" for x, y, z, b in r])


def main() -> None:
    if len(sys.argv) == 6 and sys.argv[1] == "redstone":
        print("\n".join(comandos_redstone(sys.argv[2], *(int(v) for v in sys.argv[3:6]))))
    elif len(sys.argv) >= 3 and sys.argv[1] == "ver":
        for r in sys.argv[2:]:
            ver(Path(r))
            print()
    elif len(sys.argv) == 4 and sys.argv[1] == "limpiar":
        ver(limpiar(Path(sys.argv[2]), sys.argv[3]))
        print(f"[+] {escribir_resumen(sys.argv[3]).relative_to(RAIZ)}")
    elif len(sys.argv) == 2 and sys.argv[1] == "resumenes":
        for plano in sorted(DESTINO.glob("*.mcstructure")):
            print(f"[+] {escribir_resumen(plano.stem).relative_to(RAIZ)}")
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
