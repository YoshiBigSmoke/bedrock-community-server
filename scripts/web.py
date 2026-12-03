#!/usr/bin/env python3
"""web.py — arma los datos de la página de ProyectinesCraft (web/proyectinescraft/) desde config/.

    python3 scripts/web.py      (solo librería estándar; lo llama scripts/mapa.sh antes de publicar)

La página es estática (HTML + JS, en Vercel). Lo que cambia con la temporada NO se escribe a mano en
el HTML: sale de los mismos archivos que usa el server, así nunca se contradicen.

Escribe:
  datos/temporada.json        semanas, addons de cada semana, borde, eventos, misiones del server,
                              tienda y precios (de config/temporada.toml, config/economia.toml, el
                              config.toml del hub y el del plugin de rol, y las canciones de
                              config/rocola.toml). La página calcula SOLA en qué semana vamos.
  guia/datos/indice.json      la lista de la guía: cada addon con su semana y categoría.
  guia/datos/nombres.json     id → nombre en español, para las recetas (los de Minecraft salen del
                              es_MX.lang que trae BDS; los de los addons, de sus .lang).
  guia/datos/server.json      lo propio del server: las recetas de packs/zenicraft_bp/recipes/ (salen
                              solas en la guía: una receta nueva ahí = una tarjeta nueva) y los lucky
                              blocks (config/lucky.toml: qué puede salir y qué tan seguido).

El contenido de la guía (qué hace cada addon, recetas, consejos) vive en guia/datos/addons/<slug>.json:
se edita a mano ahí.
"""
import json
import re
import sys
import unicodedata
import tomllib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import temporada  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
WEB = RAIZ / "web" / "proyectinescraft"
GUIA = WEB / "guia" / "datos"
HUB = RAIZ / "plugins" / "zenicraft-hub" / "src" / "endstone_zenicraft_hub" / "config.toml"
ROL = RAIZ / "plugins" / "zenicraft-rol" / "src" / "endstone_zenicraft_rol" / "config.toml"
MENU = RAIZ / "plugins" / "zenicraft-hub" / "src" / "endstone_zenicraft_hub" / "menu.py"
MINIJUEGOS = RAIZ / "config" / "minijuegos.toml"
CONFIG_WEB = RAIZ / "config" / "web.toml"
# Las texturas que usan los botones del menú → el item cuyo ícono se ve en la web
TEXTURA_A_ITEM = {"textures/blocks/grass_side_carried": "minecraft:grass_block", "textures/items/gold_ingot": "minecraft:gold_ingot",
                  "textures/items/book_written": "minecraft:written_book", "textures/items/netherite_sword": "minecraft:netherite_sword",
                  "textures/items/gold_nugget": "minecraft:gold_nugget", "textures/items/diamond_sword": "minecraft:diamond_sword",
                  "textures/items/book_writable": "minecraft:writable_book", "textures/items/book_normal": "minecraft:book",
                  "textures/items/emerald": "minecraft:emerald", "textures/items/clock_item": "minecraft:clock",
                  "textures/items/compass_item": "minecraft:compass"}
ROCOLA = RAIZ / "config" / "rocola.toml"
LANG_VANILLA = [RAIZ / "data/survival/resource_packs/vanilla/texts/es_MX.lang",
                RAIZ / "build/mapa/bedrock-samples/resource_pack/texts/es_MX.lang"]
TERCEROS = RAIZ / "packs" / "terceros"
PACK_SERVER = RAIZ / "packs" / "zenicraft_bp"
LUCKY = RAIZ / "config" / "lucky.toml"

# Códigos de color de Minecraft (§a...) → colores de la web
COLORES = {"0": "#3b3b3b", "1": "#5b6cff", "2": "#3fbf5f", "3": "#3fc4c4", "4": "#e0413f", "5": "#b65cff",
           "6": "#ffd36e", "7": "#b3a6cf", "8": "#7d7098", "9": "#7aa2ff", "a": "#8be38b", "b": "#6ee7ee",
           "c": "#ff7a7a", "d": "#ff86bf", "e": "#ffe66e", "f": "#f4effc"}

# Orden y nombre de las categorías de la guía. Cada addon trae su "categoria"; las que quedarían con un
# solo addon se juntan con otra (JUNTAR) para que la guía no tenga secciones de una sola tarjeta.
CATEGORIAS = [
    ("mineria", "Minería y herramientas", "⛏️"), ("viaje", "Viaje y mochilas", "🧭"),
    ("construccion", "Construcción", "🧱"), ("cocina", "Cocina y mascotas", "🍜"), ("rol", "Vida y rol", "💬"),
    ("tecnologia", "Tecnología", "⚙️"), ("exploracion", "Exploración", "🗺️"), ("bosses", "Bosses y mazmorras", "👑"),
    ("eventos", "La invasión y eventos", "☄️"),
]
JUNTAR = {"herramientas": "mineria", "mascotas": "cocina", "armas": "eventos"}


def sin_colores(texto: str) -> str:
    return re.sub(r"§.", "", texto)


def color_web(codigo: str) -> str:
    m = re.search(r"§(.)", codigo or "")
    return COLORES.get(m.group(1) if m else "a", "#8be38b")


def leer_lang(archivo: Path) -> dict:
    res = {}
    if not archivo.exists():
        return res
    for linea in archivo.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if "=" in linea and not linea.startswith("#"):
            k, v = linea.split("=", 1)
            res[k.strip()] = v.split("\t")[0].split("##")[0].strip()
    return res


# Bedrock cambió los ids (minecraft:white_wool) pero el .lang sigue con las claves viejas (tile.wool.white)
COLORES_MC = ["white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray", "light_gray", "cyan",
              "purple", "blue", "brown", "green", "red", "black"]
MADERAS = ["oak", "spruce", "birch", "jungle", "acacia", "dark_oak", "mangrove", "cherry", "pale_oak", "crimson", "warped"]
CLAVES_A_MANO = {
    "lapis_lazuli": "item.dye.blue.name", "ink_sac": "item.dye.black.name", "cod": "item.fish.name",
    "mutton": "item.muttonRaw.name", "melon_slice": "item.melon.name", "glistering_melon_slice": "item.speckled_melon.name",
    "empty_map": "item.emptyMap.name", "lava_bucket": "item.bucketLava.name", "water_bucket": "item.bucketWater.name",
    "milk_bucket": "item.milk.name", "dark_oak_log": "tile.log.big_oak.name", "oak_fence": "tile.fence.name", "nether_star": "item.netherStar.name", "totem_of_undying": "item.totem.name",
    "stone": "tile.stone.stone.name", "andesite": "tile.stone.andesite.name",
    "polished_andesite": "tile.stone.andesiteSmooth.name", "red_tulip": "tile.red_flower.tulipRed.name",
    "lily_of_the_valley": "tile.red_flower.lilyOfTheValley.name", "rose_bush": "tile.double_plant.rose.name",
    "bundle": "item.bundle", "note_block": "tile.noteblock.name",
}


def nombre_vanilla(corto: str, lang: dict) -> str | None:
    claves = [f"item.{corto}.name", f"tile.{corto}.name", CLAVES_A_MANO.get(corto, "")]
    for c in COLORES_MC:
        if corto == f"{c}_wool":
            claves.append(f"tile.wool.{ {'light_blue': 'lightBlue', 'light_gray': 'silver'}.get(c, c) }.name")
        if corto == f"{c}_dye":
            claves.append(f"item.dye.{ {'light_blue': 'lightBlue', 'light_gray': 'silver'}.get(c, c) }_new.name")
            claves.append(f"item.dye.{ {'light_blue': 'lightBlue', 'light_gray': 'silver'}.get(c, c) }.name")
    for m in MADERAS:
        for sufijo, clave in (("_planks", f"tile.planks.{m}.name"), ("_log", f"tile.log.{m}.name"),
                              ("_slab", f"tile.wooden_slab.{m}.name"), ("_fence", f"tile.fence.{m}.name")):
            if corto == m + sufijo:
                claves += [clave, f"tile.{m}{sufijo}.name"]
    for c in claves:
        if c and c in lang:
            return lang[c]
    return None


def nombres_de_items(addons: dict) -> dict:
    """{id: nombre} de todo lo que sale en las recetas de la guía."""
    lang = {}
    for f in LANG_VANILLA:
        if f.exists():
            lang = leer_lang(f)
            break
    lang_addons = {}
    for f in list(TERCEROS.glob("*/rp_*/texts/es_MX.lang")) + list(TERCEROS.glob("*/rp_*/texts/en_US.lang")):
        for k, v in leer_lang(f).items():
            lang_addons.setdefault(k, v)            # es_MX primero (está antes en la lista)
    ids = set()
    conocidos = {}
    for d in addons.values():
        for lista in ("items", "bloques"):
            for it in d.get(lista) or []:
                if isinstance(it, dict) and it.get("id") and it.get("nombre"):
                    conocidos[it["id"]] = it["nombre"]
                r = (it.get("receta") if isinstance(it, dict) else None) or {}
                for v in list((r.get("clave") or {}).values()) + list(r.get("ingredientes") or []):
                    for x in (v if isinstance(v, list) else [v]):
                        if isinstance(x, str):
                            ids.add(x)
                if isinstance(r.get("resultado"), dict) and r["resultado"].get("id"):
                    ids.add(r["resultado"]["id"])
    res = {}
    for i in sorted(ids):
        if not re.fullmatch(r"[a-z0-9_.]+:[a-z0-9_./]+", i):
            continue                               # texto libre ("1 semilla en la piedra de molino"): se ve tal cual
        ns, corto = i.split(":", 1)
        n = nombre_vanilla(corto, lang) if ns == "minecraft" else None
        n = n or conocidos.get(i) or lang_addons.get(f"item.{i}.name") or lang_addons.get(f"tile.{i}.name") \
            or lang_addons.get(f"item.{i}") or corto.replace("_", " ").capitalize()
        res[i] = n
    return res


def receta_bedrock(archivo: Path) -> dict | None:
    """Una receta de Bedrock (recipes/*.json) → el formato de las recetas de la guía."""
    d = json.loads(archivo.read_text(encoding="utf-8"))
    item = lambda x: x.get("item") if isinstance(x, dict) else x
    if "minecraft:recipe_shaped" in d:
        r = d["minecraft:recipe_shaped"]
        res = r["result"] if isinstance(r["result"], dict) else {"item": r["result"]}
        return {"tipo": "mesa", "patron": r["pattern"], "clave": {k: item(v) for k, v in r["key"].items()},
                "resultado": {"id": res["item"], "cantidad": res.get("count", 1)}}
    if "minecraft:recipe_shapeless" in d:
        r = d["minecraft:recipe_shapeless"]
        res = r["result"] if isinstance(r["result"], dict) else {"item": r["result"]}
        ingredientes = []
        for i in r["ingredients"]:
            ingredientes += [item(i)] * (i.get("count", 1) if isinstance(i, dict) else 1)
        return {"tipo": "sin_forma", "ingredientes": ingredientes, "resultado": {"id": res["item"], "cantidad": res.get("count", 1)}}
    if "minecraft:recipe_furnace" in d:
        r = d["minecraft:recipe_furnace"]
        return {"tipo": "horno", "ingredientes": [item(r["input"])], "resultado": {"id": item(r["output"]), "cantidad": 1}}
    return None


def nombres_del_pack() -> dict:
    """Nombre de cada bloque/item del pack del server (su minecraft:display_name, sin colores)."""
    res = {}
    for f in list(PACK_SERVER.glob("blocks/*.json")) + list(PACK_SERVER.glob("items/*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        cosa = d.get("minecraft:block") or d.get("minecraft:item") or {}
        ident = cosa.get("description", {}).get("identifier")
        nombre = cosa.get("components", {}).get("minecraft:display_name")
        if isinstance(nombre, dict):
            nombre = nombre.get("value")
        if ident and nombre:
            res[ident] = sin_colores(nombre)
    return res


def lucky_blocks(t: dict) -> dict:
    """Qué puede salir de un lucky block. Las secciones (buenas, malas, chistosas) son los títulos de
    comentario de config/lucky.toml: el que esté arriba de cada [[suerte]]."""
    if not LUCKY.exists():
        return {}
    texto = LUCKY.read_text(encoding="utf-8")
    seccion, secciones = "buenas", []
    for linea in texto.splitlines():
        m = re.match(r"#\s+(BUENAS|MALAS|CHISTOSAS)", linea)
        if m:
            seccion = m.group(1).lower()
        elif linea.strip() == "[[suerte]]":
            secciones.append(seccion)
    datos = tomllib.loads(texto)
    suertes = []
    for s, sec in zip(datos.get("suerte", []), secciones):
        if "survival" not in s.get("tablas", ["survival"]):
            continue
        cant = s.get("cantidad")
        n = f"{cant[0]} a {cant[1]}" if isinstance(cant, list) and len(cant) == 2 else str(cant or "")
        suertes.append({"id": s["id"], "texto": sin_colores(s["mensaje"]).replace("{n}", n),
                        "peso": s["peso"], "desde": s.get("desde", 0), "tipo": sec})
    return {"suertes": suertes}


def semana_abierta() -> int:
    """config/web.toml [temporada] semana_abierta: el server abrió la semana 1 antes de su fecha."""
    if not CONFIG_WEB.exists():
        return 0
    return int(tomllib.loads(CONFIG_WEB.read_text(encoding="utf-8")).get("temporada", {}).get("semana_abierta", 0))


def servidor(t: dict) -> dict:
    """La dirección del server, SOLO a partir de `publicar_desde` (config/web.toml). Antes de esa fecha no
    se escribe en ningún archivo de la web: así ni viendo el código de la página se puede sacar."""
    if not CONFIG_WEB.exists():
        return {}
    w = tomllib.loads(CONFIG_WEB.read_text(encoding="utf-8"))
    s, c = w.get("servidor", {}), w.get("consolas", {})
    hoy = datetime.now(ZoneInfo(t["temporada"]["zona"])).date()
    res = {"nombre": s.get("nombre"), "dns": c.get("dns"), "dns2": c.get("dns2"), "dns_ps": c.get("dns_playstation"),
           "bot": c.get("bot") or None}
    desde = s.get("publicar_desde")
    if desde and hoy < desde:
        res["revela"] = desde.isoformat()
    else:
        res |= {"ip": s.get("direccion"), "puerto": s.get("puerto")}
    return res


def main():
    t = temporada.cargar()
    eco = tomllib.loads((RAIZ / "config" / "economia.toml").read_text(encoding="utf-8"))
    hub = tomllib.loads(HUB.read_text(encoding="utf-8")) if HUB.exists() else {}
    catalogo = {a["slug"]: a for a in tomllib.loads((RAIZ / "config" / "addons.toml").read_text(encoding="utf-8"))["addon"]}

    addons = {}
    for f in sorted((GUIA / "addons").glob("*.json")):
        addons[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    abre = temporada.semana_de_addon(t)

    tem = t["temporada"]
    semanas = []
    for n, s in enumerate(t["semana"], start=1):
        semanas.append({
            "n": n, "nombre": s["nombre"], "color": color_web(s.get("color", "")),
            "resumen": sin_colores(s["resumen"]), "anuncio": sin_colores(s["anuncio"]),
            "borde": s["borde"], "borde_nether": s["borde_nether"],
            "addons": [{"slug": a, "nombre": addons.get(a, {}).get("nombre") or a} for a in s["addons"]],
        })
    eventos = []
    for e in t.get("evento", []):
        eventos.append({k: e[k] for k in ("id", "tipo", "semana", "tema", "cuando", "votacion", "resultados",
                                          "premios", "premio", "cantidad") if k in e})
    misiones_server = [{"semana": m["semana"], "texto": m["texto"], "pista": m.get("pista", ""), "premio": m.get("premio", 0)}
                       for m in t.get("mision", []) if m.get("para") == "server"]
    diarias = {}
    for m in t.get("mision", []):
        if m.get("para") != "server":
            diarias.setdefault(m["para"], []).append({"texto": m["texto"], "premio": m.get("premio", 0), "desde": m.get("desde", 1)})
    e = eco.get("economia", {})
    tienda = []
    for c in eco.get("tienda", {}).get("categoria", []):
        tienda.append({"nombre": sin_colores(c["nombre"]), "semana": c.get("semana", 0),
                       "items": [{"id": i["id"], "nombre": sin_colores(i["nombre"]), "precio": i["precio"],
                                  "cantidad": i.get("cantidad", 1), "semana": i.get("semana", c.get("semana", 0))}
                                 for i in c.get("item", [])]})
    nombres_venta = eco.get("nombres", {})
    vender = [{"id": k, "nombre": nombres_venta.get(k, k), "precio": v} for k, v in eco.get("vender", {}).items()]
    # los botones de la brújula, leídos del código del menú (así la web no se queda vieja si cambian)
    brujula = []
    if MENU.exists():
        codigo = MENU.read_text(encoding="utf-8")
        cuerpo = codigo[codigo.find("def abrir_menu"):]
        cuerpo = cuerpo[:cuerpo.find("send_form")]
        for texto, icono in re.findall(r'Button\("((?:[^"\\]|\\.)*)",\s*icon="([^"]+)"', cuerpo):
            texto = texto.replace("\\n", "\n")
            brujula.append({"texto": texto, "icono": TEXTURA_A_ITEM.get(icono, ""), "clave": sin_colores(texto.split("\n")[0]).strip(" ⚔")})
    juegos = []
    if MINIJUEGOS.exists():
        mj = tomllib.loads(MINIJUEGOS.read_text(encoding="utf-8"))
        for clave, j in mj.items():
            if isinstance(j, dict) and "nombre" in j and "descripcion" in j:
                juegos.append({"id": clave, "nombre": j["nombre"], "descripcion": j["descripcion"], "min": j.get("min", 1),
                               "max": j.get("max", 1), "premio": j.get("premio", 0), "premio_record": j.get("premio_record"),
                               "minutos": j.get("minutos")})
        juegos = {"juegos": juegos, "por_dia": mj.get("premios", {}).get("por_dia")}
    datos = {
        "temporada": {"numero": tem["numero"], "nombre": tem["nombre"], "inicio": tem["inicio"].isoformat(),
                      "zona": tem["zona"], "cambio_de_semana": tem["cambio_de_semana"],
                      # la semana que ya está abierta aunque la fecha diga menos (config/web.toml [temporada])
                      "semana_minima": semana_abierta()},
        "semanas": semanas,
        "eventos": eventos,
        "misiones": {"server": misiones_server, "diarias": diarias},
        "economia": {"moneda": e.get("moneda", "Pines"), "saldo_inicial": e.get("saldo_inicial"),
                     "bono_diario": e.get("bono_diario"), "tienda": tienda},
        "servidor": servidor(t),
        "muerte": hub.get("muerte", {}),
        "camas": hub.get("camas", {}),
        "vender": vender,
        "brujula": brujula,
        "minijuegos": juegos,
        # bodas y rocola (plugin zenicraft-rol) + las canciones que hay en la rocola
        "rol": (tomllib.loads(ROL.read_text(encoding="utf-8")) if ROL.exists() else {}) | {
            "canciones": [c.get("titulo", "") for c in
                          (tomllib.loads(ROCOLA.read_text(encoding="utf-8")).get("cancion", []) if ROCOLA.exists() else [])]},
        "boss": {k: v for k, v in t.get("boss", {}).items() if k in ("min_jugadores", "minutos_reunion", "minutos_limite")},
    }
    (WEB / "datos").mkdir(parents=True, exist_ok=True)
    (WEB / "datos" / "temporada.json").write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")

    orden = {c[0]: i for i, c in enumerate(CATEGORIAS)}
    indice = {
        "categorias": [{"id": c, "nombre": n, "icono": i} for c, n, i in CATEGORIAS],
        "addons": sorted(({"slug": s, "nombre": d.get("nombre", s),
                           # el ícono del addon en la guía: su primer item (los JSON ponen primero lo importante)
                           "icono": next((x["id"] for x in (d.get("items") or []) + (d.get("bloques") or [])
                                          if isinstance(x, dict) and re.fullmatch(r"[a-z0-9_]+:[a-z0-9_]+", x.get("id", ""))), None),
                           "categoria": JUNTAR.get(d.get("categoria", "rol"), d.get("categoria", "rol")),
                           "lema": d.get("lema", ""), "autor": d.get("autor"), "semana": abre.get(s),
                           "estructuras": sum(1 for x in d.get("estructuras") or [] if isinstance(x, dict)),
                           "addon": catalogo.get(s, {}).get("nombre", "").split(" (")[0].split(" — ")[0]}
                          for s, d in addons.items() if s in abre),
                         key=lambda a: (orden.get(a["categoria"], 99), a["semana"] or 9, a["nombre"])),
    }
    (GUIA / "indice.json").write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
    del_pack = nombres_del_pack()
    recetas = []
    for f in sorted(PACK_SERVER.glob("recipes/*.json")):
        r = receta_bedrock(f)
        if r:
            recetas.append({"id": r["resultado"]["id"], "nombre": del_pack.get(r["resultado"]["id"], r["resultado"]["id"]),
                            "receta": r})
    for r in recetas:
        en_tienda = [{"nombre": sin_colores(i["nombre"]), "precio": i["precio"]}
                     for c in eco.get("tienda", {}).get("categoria", []) for i in c.get("item", []) if i.get("id") == r["id"]]
        if en_tienda:
            r["tienda"] = en_tienda
    server = {"recetas": recetas, "lucky": lucky_blocks(t)}
    (GUIA / "server.json").write_text(json.dumps(server, ensure_ascii=False, indent=1), encoding="utf-8")
    addons["_server"] = {"items": [{"id": r["id"], "nombre": r["nombre"], "receta": r["receta"]} for r in recetas]}
    nombres = nombres_de_items(addons)
    del addons["_server"]
    # para el buscador de la guía: los mobs, bosses y estructuras de cada addon (los items van en buscar.json,
    # que arma scripts/recetario.py). [tipo, nombre, slug, ancla] — la ancla es la misma que pone la página.
    def ancla(x):
        base = (x.get("id") or x.get("nombre") or "").lower()
        base = "".join(c for c in unicodedata.normalize("NFD", base) if unicodedata.category(c) != "Mn")
        return "x-" + re.sub(r"[^a-z0-9]+", "-", base)
    extra = []
    for slug, d in addons.items():
        for tipo, lista in (("mob", "mobs"), ("estructura", "estructuras")):
            for x in d.get(lista) or []:
                if isinstance(x, dict) and x.get("nombre"):
                    extra.append(["boss" if x.get("es_boss") else tipo, x["nombre"], slug, ancla(x)])
    (GUIA / "buscar-guia.json").write_text(json.dumps(extra, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    nombres.update(del_pack)
    (GUIA / "nombres.json").write_text(json.dumps(nombres, ensure_ascii=False, indent=0), encoding="utf-8")
    fuera = sorted(set(addons) - set(abre))
    print(f"[+] datos/temporada.json: {len(semanas)} semanas, {len(eventos)} eventos")
    print(f"[+] guia/datos/indice.json: {len(indice['addons'])} addons" + (f" (sin semana, no salen: {', '.join(fuera)})" if fuera else ""))
    print(f"[+] guia/datos/nombres.json: {len(nombres)} nombres")
    print(f"[+] guia/datos/server.json: {len(recetas)} recetas del server, {len(server['lucky'].get('suertes', []))} suertes de lucky block")


if __name__ == "__main__":
    main()
