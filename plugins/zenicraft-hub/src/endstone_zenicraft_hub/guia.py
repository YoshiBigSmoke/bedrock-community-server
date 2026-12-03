"""La Guía de ProyectinesCraft: un libro (solo existe en el spawn) que abre un menú con secciones.

Para agregar o cambiar una sección: edita SECCIONES. Cada una es (título del botón, ícono, texto).
Lo de la temporada (qué semana abre cada addon, la página "La Temporada") NO se escribe aquí:
sale de config/temporada.toml, que viaja dentro de la wheel (ver pyproject.toml).
"""

import tomllib
from importlib import resources

from endstone import Player
from endstone.form import ActionForm, Button

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]

TEMPORADA = tomllib.loads(resources.files(__package__).joinpath("temporada.toml").read_text(encoding="utf-8"))
AJUSTES = tomllib.loads(resources.files(__package__).joinpath("config.toml").read_text(encoding="utf-8"))
_ABRE = {slug: n for n, s in enumerate(TEMPORADA["semana"], start=1) for slug in s["addons"]}


def sem(slug: str) -> str:
    """Etiqueta gris '(semana N)' del addon, sacada de la temporada."""
    return f"§7(semana {_ABRE[slug]})§r" if slug in _ABRE else "§7(fuera de temporada)§r"


def _pagina_temporada() -> str:
    t = TEMPORADA["temporada"]
    inicio = t["inicio"]
    lineas = [f"§l§6{t['nombre']}§r — cada semana se abre algo nuevo",
              f"§7Arranca el lunes {inicio.day} de {MESES[inicio.month - 1]}.§r", ""]
    for n, s in enumerate(TEMPORADA["semana"], start=1):
        lineas.append(f"{s.get('color', '§a')}{n}. {s['nombre']}§r: {s['resumen']}. §7Mundo ±{s['borde']}.§r")
    lineas += ["", "§7Habrá monedas, tienda, misiones (también en equipo) y concursos de construcción.",
               "§7Todo es opcional: si solo quieres echar desmadre con los camaradas, adelante."]
    return "\n".join(lineas)


def _pagina_muerte_y_borde() -> str:
    m = AJUSTES["muerte"]
    camas = AJUSTES["camas"]
    # La Guía no sabe en qué semana vamos (eso se decide al arrancar): listamos todas
    crece = "\n".join(f" · semana {n}: §b±{s['borde']}§r (Nether ±{s['borde_nether']})"
                      for n, s in enumerate(TEMPORADA["semana"], start=1))
    return f"""§l§cSi mueres§r
Tus cosas se quedan tiradas donde moriste. Al reaparecer te llega una
§cestrella brillante§r («Volver a donde moriste»): si la §btocas§r te lleva ahí. Cuesta §6{m['precio']} Pines§r (te pregunta antes) y llegas con
§a{m['inmune_segundos']} s de inmunidad§r: no te pasa nada, pero tú tampoco le puedes pegar a
otros jugadores. Sirve una vez; si vuelves a morir, te llega otra.
Si moriste en lava, te deja en la orilla. Al vacío: se pierde todo.

§l§2Tus camas§r: §ltoca una cama§r y se guarda (hasta {camas['maximo']}).
Al reaparecer te pregunta §2¿dónde quieres aparecer?§r: en una de tus
camas (§6{camas['precio']} Pines§r) o quedarte donde estás (gratis).
§7El pozo del spawn te lleva a tu cama más reciente. Sin cama, al azar.
§2Llavero de viaje§r (tienda, 300 Pines): viaja a tus camas o §bcon un amigo§r
(si te dice que sí), gratis, cada {camas['llavero_espera_segundos'] // 60} min. No sirve si te acaban de pegar.

§l§cEl borde del mundo§r
El mapa es un cuadrado alrededor del spawn que crece con la temporada,
para que todos andemos cerca (±1000 = de -1000 a 1000 en X y en Z):
{crece}
Un portal del Nether a más de §bborde/8§r del centro no te deja salir
(caerías fuera del borde). El End no tiene borde."""


def _pagina_lucky() -> str:
    # Los horarios de la lluvia salen de la temporada (los [[evento]] tipo "lluvia_lucky")
    horas = " y ".join(c for e in TEMPORADA.get("evento", []) if e.get("tipo") == "lluvia_lucky"
                       for c in e.get("cuando", [])) or "cuando el admin diga"
    return f"""§l§eLucky Blocks§r
Rómpelo y algo pasa: §adiamantes, armadura, Pines, un tótem...§r
o §clos del SAT, TNT, arañas, un MLG desde el cielo§r... o nada.
§7Nunca rompen construcciones: la TNT y los creepers que salen de
§7un lucky block explotan de mentira (pero sí duelen).

§l§6Cómo se consiguen§r
 · §6Tienda§r (en la brújula)
 · §bCrafteo§r: 8 lingotes de oro alrededor de un §bsoltador§r
 · §aMisiones§r: algunas diarias dan uno de premio
 · §eLluvia de lucky blocks§r: {horas} (hora de CDMX).
   Solo les toca a los conectados. Si estás en el spawn, se
   guardan en tu inventario del survival.

§7Ábrelos lejos de tu casa... por si las moscas."""


SECCIONES = [
    ("§d§lCómo funciona", "textures/items/compass_item", """§l§dProyectinesCraft§r

§6Spawn§r (esta isla): solo traes la §bbrújula§r y esta §eguía§r.
Toca la brújula para viajar. Aquí no se rompe nada ni hay peleas.

§2Survival§r: tu mundo de verdad, con un §linventario aparte§r:
lo que juntes allá se queda allá, y al volver al spawn se guarda solo.
La primera vez empiezas vacío y en un lugar al azar. Después, el pozo
te lleva a tu §lcama§r (tócala una vez) o a donde te quedaste.
Al entrar al server siempre llegas aquí; al survival, por el pozo.

§7Para volver al spawn desde el survival: §b/spawn§7 en el chat.
§6Buzón de ideas§r: en la brújula. ¡Todo lo que se te ocurra!"""),

    ("§6§lLa Temporada", "textures/items/clock_item", _pagina_temporada()),

    ("§c§lMorir y el borde", "textures/items/totem", _pagina_muerte_y_borde()),

    ("§e§lLucky Blocks", "textures/blocks/lucky_block", _pagina_lucky()),

    ("§5§lMinijuegos", "textures/items/diamond_sword", """§l§5Minijuegos§r §7(brújula → Minijuegos)

§aParkour§r §7(solo)§r: llega a la meta lo más rápido que puedas. Tu
tiempo queda en los récords. §7Esmeralda = volver al checkpoint.
§6Sumo§r §7(2)§r: tira a tu rival de la plataforma. Gana quien lleve 2 rondas.
§cTNT Run§r §7(2-8)§r: el piso desaparece donde pisas. Gana el último.
§eLucky Block Wars§r §7(2-8)§r: islas con lucky blocks, puentes y pelea.

Te anotas en la fila y cuando hay suficientes empieza solo (te avisamos).
¿Estás solo? §e«Jugar solo (práctica)»§r: sin premios.
Ganar da §6Pines§r (unas veces al día por juego).

Tu inventario del survival se queda guardado mientras juegas, y
nadie muere de verdad: el golpe que te mataría te elimina.
§7Para salir: el §ctinte rojo§7 de tu barra."""),

    ("§2§lMinería y árboles", "textures/items/diamond_pickaxe", f"""§l§2Capytator§r {sem('capytator')}

Te llega solo al entrar (si lo pierdes: §b1 palo§r en la mesa).
§bClic derecho§r con él = tus ajustes. §bAgachado + clic§r = prende/apaga todo.

§lAgáchate mientras rompes§r:
 · Hacha en tronco → §ltala el árbol completo§r
 · Pico en mineral → §lhasta 8 bloques de la veta§r
 · Azada en cultivos → cosecha el área · Pala en arena/grava → el grupo
Balde vacío + agachado en agua/lava → llena varios baldes.

§eMartillos§r: 5 del material + 2 palos (§7AAA / ABA / _B_§r).
Sin agacharte rompen en área (3×3, 5×5, túnel...; cámbialo en el menú).
Netherita: en la mesa de herrería. §7Cambia de slot para cancelar."""),

    ("§9§lMochilas", "textures/items/book_writable", f"""§l§9BONY162's Backpacks§r {sem('bony162backpacks')}

10 mochilas; la básica: §b7 cuero + 1 cuerda + 1 cofre§r al centro.
Póntela en la §lsegunda mano§r. En el suelo funciona como cofre;
golpéala y se te equipa sola.

Mejoras (agachado + interactuar con ella):
 · §bImán§r (lingote de netherita): jala los items cercanos
 · §bCandado§r (fragmento de eco): solo tú la abres
 · §bTumba§r: al morir tus cosas se guardan en la mochila
 · Páginas extra, auto-ordenar (brújula), auto-tótem, luces"""),

    ("§3§lWaystones y elevadores", "textures/items/ender_pearl", f"""§l§3Simple Waystone§r {sem('simple-waystone')}
§bWarpstone§r: 4 fragmentos de amatista + 4 perlas de ender + tinte morado.
§bWaystone§r: 8 bloques de un material alrededor de 1 Warpstone.
Ponle nombre; §bclic§r = lista de destinos (cuesta un poco de XP).
Hierro/diamante/netherita encima la abaratan (70% / 50% / gratis).

§l§3Elevadores§r {sem('open-blocks-elevators')}
§b8 lanas de un color + 1 perla de ender§r. Pon 2 en la misma columna
(hasta 128 de distancia): §bsalta§r para subir, §bagáchate§r para bajar.
Clic con un bloque = camuflaje. Mano vacía = opciones (privado...)."""),

    ("§e§lConstrucción", "textures/blocks/planks_oak", f"""§l§eMuebles y bloques§r {sem('fabulous-furnished')}

§6Fabulous Furniture§r: sillas, mesas, lámparas, cocinas y mucho más
para que tu casa se vea increíble.
§6Architectual Blocks§r: más de §l500 variantes de piedra§r — búscalas en
la §bcortadora de piedra§r.

§7Habrá §lconcursos de construcción§r§7 con tema semanal y premios."""),

    ("§a§lCocina y mascotas", "textures/items/bread", f"""§l§aKaleidoscope Cookery§r {sem('kaleidoscope-cookery-unofficial')}
Cocina tipo Farmer's Delight: cultivos nuevos, platillos, ollas y
utensilios. La comida buena da mejores efectos.

§l§aItem Pets§r {sem('item-pets')}
Mascotas que viven en tu barra y te dan habilidades.
§7Ojo: la mascota Cama salta la noche para TODOS."""),

    ("§d§lRol: bodas y rocola", "textures/items/gold_nugget", f"""§l§dBodas§r
Brújula → §dBodas§r → le propones matrimonio a alguien conectado.
El anillo cuesta Pines, pero solo se cobra si te dice que sí.
Si te dice que no... se entera todo el server.
Casados: §aIr con mi pareja§r (te deja junto a tu pareja en el survival)
y §cDivorciarse§r (más caro que casarse, y también se anuncia).

§l§6Rocola§r
§lAgáchate§r y toca un §6tocadiscos§r con la §lmano vacía§r: eliges una
canción del server y la oyen todos los que estén cerca. Cuesta Pines.
§7¿Quieres tu canción? Pídesela al admin.

§l§dPhoenix Family§r {sem('phoenixfamily')}
Aldeas de gente (no aldeanos) en terreno nuevo: platica, regala,
cásate y ten bebés que crecen.

§l§dSentarse, celular y memes§r {sem('real-vanilla-sit')}
§7·§r Mano vacía en escaleras, losas o alfombras: te sientas.
§7·§r §dMobile Phones§r: celular para mandar mensajes (y cosas) a tus amigos.
§7·§r §dMeme Soundboard§r: sonidos meme que oyen todos los cercanos."""),

    ("§7§lFábricas", "textures/items/redstone_dust", f"""§l§7Clasificadores§r {sem('hartlogistics')}
§6HartLogistics§r: clasifica items en cofres normales con tolvas.

§l§7UtilityCraft§r {sem('utilitycraft')}
Máquinas, generadores, energía, procesado de minerales y
§lalmacenamiento digital§r (terminal para ver todo tu almacén).
§6Advanced Drills§r {sem('advanced-drills')}: taladros 3×3 que se calientan si abusas.

§cRegla: máximo ~30 máquinas por persona§r §7(para no trabar el server)§r."""),

    ("§b§lExploración", "textures/items/map_filled", f"""§l§bEstructuras nuevas§r {sem('trek-structures')}

§6Trek Structures§r: más de 100 estructuras y 7 estilos de aldea.
§6Underground Expansion§r: aldeas en cuevas, minas y una fortaleza.

§7Solo aparecen en §lterreno nuevo§r§7: ¡hay que ir lejos a explorar!"""),

    ("§c§lBosses y mazmorras", "textures/items/netherite_sword", f"""§l§cAlylica's Dungeons§r {sem('alylicas-dungeons-addon-2-2')}
Mazmorras con bosses dormidos que despiertan cuando llegas (solo en
terreno nuevo), artefactos con habilidades, flechas especiales y
dimensiones raras (§bAncient Hunts§r). §7Ojo: el creeper está modificado.

§l§cBosses of Mass Destruction§r {sem('bosses-of-mass-destruction-unofficial-port')}
 · §6Night Lich§r: mata 50 no-muertos → Estrella de almas → su torre
 · §6Nether Gauntlet§r: arena enterrada en el Nether
 · §6Obsidilith§r: en las islas exteriores del End
 · §6Void Blossom§r: craftea un Lirio del Vacío y síguelo
§7Rompen bloques: pelea lejos de las bases."""),

    ("§4§lLa invasión", "textures/items/fireball", f"""§l§4La invasión§r {sem('invasion-code-red-addon')}

§6Invasion Code Red§r: las §lraids§r con Evoker traen un boss al azar
(samurái, ninja, la madre de los creepers...). Hay creepers gigantes
y bosses que rompen bloques al caminar.
§6More Events§r: lluvia de meteoritos, luna de sangre, tornados.
§6Orbital Arsenal / Railgun§r: ataques orbitales desde el espacio.

§c§lRegla de oro:§r§c nunca contra bases ajenas sin permiso.
§7El spawn está protegido: ahí no cae nada."""),

    ("§8§lReglas y comandos", "textures/items/book_enchanted", """§l§6Reglas§r
§a1.§r Respeto a todos: esto es para divertirnos.
§a2.§r Nada de grief: no rompas ni robes lo de otros.
§a3.§r Nada de hacks ni clientes modificados.
§a4.§r Armas orbitales y explosivos: nunca contra bases ajenas.

§l§6Comandos§r
§b/spawn§r  volver al spawn (desde el survival)
§b/menu§r   abrir el menú de viaje (en el spawn)

§l§6Créditos§r
Spawn japonés: §eDanchik1949§r (Planet Minecraft). Addons: Capytator,
Simple Waystone, BONY162's Backpacks, OpenBlocks Elevator, Fabulous
Furniture, Architectual Blocks, Kaleidoscope Cookery, Item Pets,
HartLogistics, UtilityCraft, Advanced Drills, Trek Structures,
Underground Expansion, Alylica's Dungeons, Bosses of Mass Destruction,
Invasion Code Red, More Events, Orbital Arsenal/Railgun. ¡Gracias!"""),
]

def abrir_guia(jugador: Player) -> None:
    botones = [Button(titulo, icon=icono, on_click=lambda j, t=titulo, x=texto: _abrir_seccion(j, t, x))
               for titulo, icono, texto in SECCIONES]
    jugador.send_form(ActionForm(title="§e§lGuía ProyectinesCraft", content="§7¿Qué quieres saber?",
                                 buttons=botones))


def _abrir_seccion(jugador: Player, titulo: str, texto: str) -> None:
    jugador.send_form(ActionForm(title=titulo, content=texto,
                                 buttons=[Button("§l« Volver a la guía", on_click=abrir_guia)]))
