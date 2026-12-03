#!/usr/bin/env python3
"""importar-build.py — convierte un build (mundo de Java o Bedrock) en piezas .mcstructure de Bedrock.

Uso (con el venv de herramientas):
    .venv/bin/python scripts/importar-build.py <mundo> <x0,y0,z0> <x1,y1,z1> <salida/> <prefijo>

    <mundo>     carpeta del mundo descargado (la que tiene level.dat)
    x0..z1      esquinas de la caja a recortar, en coordenadas del mundo ORIGEN
    <salida/>   carpeta structures/<namespace>/ de un behavior pack
    <prefijo>   nombre base de las piezas: <prefijo>_<i>_<j>.mcstructure

Por qué piezas: Bedrock no guarda estructuras de más de 64 bloques de ancho/largo.
Cortamos en piezas de máximo PIEZA×PIEZA y cada una se coloca con /structure load.

Cómo funciona la conversión: Amulet lee cada chunk del mundo origen y lo pasa a su
formato "universal"; al guardarlo en el .mcstructure lo traduce a los IDs y estados
de bloque de Bedrock (PyMCTranslate). Java y Bedrock NO nombran igual los bloques.
"""
import json
import sys
from pathlib import Path

import amulet
from amulet.api.errors import ChunkDoesNotExist, ChunkLoadError
from amulet.api.selection import SelectionBox, SelectionGroup
from amulet.level.formats.mcstructure import MCStructureFormatWrapper

PIEZA = 52  # menor que 64, el límite de Bedrock
DIM = "minecraft:overworld"


def rangos(a, b, paso):
    """Parte [a, b] (inclusivo) en tramos de máximo `paso` bloques."""
    return [(i, min(i + paso - 1, b)) for i in range(a, b + 1, paso)]


def exportar_pieza(nivel, caja, destino, version):
    wrapper = MCStructureFormatWrapper(str(destino))
    wrapper.create_and_open("bedrock", version, SelectionGroup([caja]), overwrite=True)
    wrapper.translation_manager = nivel.translation_manager
    dim_destino = wrapper.dimensions[0]
    for cx, cz in caja.chunk_locations():
        try:
            wrapper.commit_chunk(nivel.get_chunk(cx, cz, DIM), dim_destino)
        except (ChunkDoesNotExist, ChunkLoadError):
            continue  # chunk vacío en el origen: nada que copiar
    wrapper.save()
    wrapper.close()


def main():
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    mundo, p0, p1, salida, prefijo = sys.argv[1:]
    x0, y0, z0 = map(int, p0.split(","))
    x1, y1, z1 = map(int, p1.split(","))
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)

    nivel = amulet.load_level(mundo)
    # La versión de Bedrock más nueva que conoce el traductor
    version = max(nivel.translation_manager.version_numbers("bedrock"))
    print(f"Origen: {nivel.level_wrapper.platform} {nivel.level_wrapper.version} → Bedrock {version}")

    piezas = []
    for i, (ax, bx) in enumerate(rangos(x0, x1, PIEZA)):
        for j, (az, bz) in enumerate(rangos(z0, z1, PIEZA)):
            # SelectionBox es semiabierta [min, max): por eso el +1
            caja = SelectionBox((ax, y0, az), (bx + 1, y1 + 1, bz + 1))
            nombre = f"{prefijo}_{i}_{j}"
            exportar_pieza(nivel, caja, salida / f"{nombre}.mcstructure", version)
            # offset = dónde cae la esquina mínima de la pieza respecto a la del build completo
            piezas.append({"nombre": nombre, "offset": [ax - x0, 0, az - z0],
                           "tamano": [bx - ax + 1, y1 - y0 + 1, bz - az + 1]})
            print(f"  {nombre}: {piezas[-1]['tamano']} en offset {piezas[-1]['offset']}")
    nivel.close()

    meta = {"origen": {"min": [x0, y0, z0], "max": [x1, y1, z1]},
            "tamano": [x1 - x0 + 1, y1 - y0 + 1, z1 - z0 + 1], "piezas": piezas}
    (salida / f"{prefijo}.json").write_text(json.dumps(meta, indent=2))
    print(f"Listo: {len(piezas)} piezas + {prefijo}.json en {salida}")


if __name__ == "__main__":
    main()
