// recetario.js — la parte de "Minecraft" de la guía: íconos reales, la mesa de crafteo como en el juego,
// la página de cada item (cómo se hace y para qué sirve) y el buscador que entiende nombres "a lo mexicano".
// Los datos los arma scripts/recetario.py (recetas, íconos) y scripts/web.py (sinónimos y lo de los addons).

const RC = (() => {
  const { el } = ZC;
  let indice = null, indiceListo = null;     // datos/buscar.json
  const porId = new Map();                   // id → {id, n, e, a, i, c}
  const fuentes = {};                        // "minecraft" | slug → promesa de datos/recetario/<f>.json
  let usos = null, sinonimos = null, sinonimosListos = null, donde = null, extraGuia = null;
  let tags = {}, nombreTag = {};

  const cargarIndice = () => (indiceListo ??= fetch("datos/buscar.json").then((r) => r.json()).then((d) => {
    indice = d;
    for (const [id, n, e, a, i, c] of d.items) porId.set(id, { id, n, e, a, i, c });
    return d;
  }));
  const cargarFuente = (f) => (fuentes[f] ??= fetch(`datos/recetario/${f}.json`).then((r) => (r.ok ? r.json() : { items: {}, recetas: [] })));
  const cargarMinecraft = () => cargarFuente("minecraft").then((d) => { tags = d.tags || {}; nombreTag = d.nombre_tag || {}; return d; });
  const cargarUsos = () => (usos ??= fetch("datos/usos.json").then((r) => r.json()));
  const cargarDonde = () => (donde ??= fetch("datos/donde.json").then((r) => r.json()).catch(() => ({})));
  const cargarSinonimos = () => (sinonimosListos ??= fetch("datos/sinonimos.json").then((r) => r.json()).catch(() => ({})).then((s) => (sinonimos = s)));
  const cargarExtra = () => (extraGuia ??= fetch("datos/buscar-guia.json").then((r) => r.json()).catch(() => []));

  const item = (id) => porId.get(id);
  let nombresFuente = {};             // slug → nombre del addon (lo pone la guía con setFuentes)
  const nombreFuente = (f) => nombresFuente[f] || (f === "proyectinescraft" ? "ProyectinesCraft" : f);
  const nombre = (id) => {
    if (!id) return "";
    if (id.startsWith("#")) return nombreTag[id] || "Cualquier " + id.split(":").pop().replace(/_/g, " ");
    return porId.get(id)?.n || id.split(":").pop().replace(/_/g, " ");
  };

  // ======================================================== íconos (un pedazo del atlas de su fuente)
  function pintar(span, id, tam) {
    const it = porId.get(id);
    if (!it || it.i < 0 || !indice) {
      span.classList.add("sin");
      span.style.backgroundImage = "";
      span.textContent = (nombre(id) || "?").trim().charAt(0).toUpperCase();
      return;
    }
    const cols = indice.cols;
    span.classList.remove("sin");
    span.textContent = "";
    span.style.backgroundImage = `url(${indice.atlas[it.a]})`;
    span.style.backgroundSize = `${cols * tam}px auto`;
    span.style.backgroundPosition = `${-(it.i % cols) * tam}px ${-Math.floor(it.i / cols) * tam}px`;
  }
  function icono(id, tam = 32) {
    const span = el("span", { class: "ico-mc", "aria-hidden": "true", style: { width: tam + "px", height: tam + "px", fontSize: Math.round(tam * 0.5) + "px" } });
    pintar(span, id, tam);
    return span;
  }

  // Los grupos ("cualquier tablón") van rotando su ícono, como en el libro de recetas del juego
  const ciclos = new Set();
  setInterval(() => {
    for (const c of ciclos) {
      if (!c.slot.isConnected) { ciclos.delete(c); continue; }
      c.k = (c.k + 1) % c.ids.length;
      pintar(c.ico, c.ids[c.k], c.tam);
      c.slot.title = nombre(c.ids[c.k]) + " (" + nombre(c.tag) + ")";
    }
  }, 1100);

  // ======================================================== las estaciones y su "pantalla"
  const ESTACION = {
    mesa: ["minecraft:crafting_table", "Mesa de crafteo"], sin_forma: ["minecraft:crafting_table", "Mesa de crafteo · en cualquier orden"],
    horno: ["minecraft:furnace", "Horno"], alto_horno: ["minecraft:blast_furnace", "Alto horno (más rápido, solo minerales)"],
    ahumador: ["minecraft:smoker", "Ahumador (más rápido, solo comida)"], fogata: ["minecraft:campfire", "Fogata (sin combustible)"],
    cortapiedras: ["minecraft:stonecutter_block", "Cortapiedras"], pociones: ["minecraft:brewing_stand", "Puesto de destilado"],
    herreria: ["minecraft:smithing_table", "Mesa de herrería"], cartografia: ["minecraft:cartography_table", "Mesa de cartografía"],
  };
  const T = () => (window.matchMedia("(max-width: 699px)").matches ? 32 : 36);

  function slot(ing, cant = 1, grande = false) {
    const tam = grande ? T() + 12 : T();
    if (!ing) return el("span", { class: "mc-slot" + (grande ? " grande" : "") });
    const ids = ing.startsWith("#") ? (tags[ing] || []) : [ing];
    const primero = ids[0] || ing;
    const a = el("a", { class: "mc-slot" + (grande ? " grande" : ""), href: `#item/${encodeURIComponent(primero)}`, title: nombre(ing) },
      icono(primero, tam));
    if (ids.length > 1) {
      const c = { slot: a, ico: a.firstChild, ids, k: 0, tam, tag: ing };
      a.title = nombre(ids[0]) + " (" + nombre(ing) + ")";
      a.addEventListener("click", () => { a.href = `#item/${encodeURIComponent(c.ids[c.k])}`; });
      ciclos.add(c);
    }
    if (cant > 1) a.append(el("span", { class: "cant" }, String(cant)));
    return a;
  }
  const flecha = () => el("span", { class: "mc-flecha", "aria-hidden": "true" });
  const mas = () => el("span", { class: "mc-mas", "aria-hidden": "true" }, "+");

  function rejilla(celdas) {
    while (celdas.length < 9) celdas.push(null);
    return el("div", { class: "mc-rejilla" }, celdas.slice(0, 9).map((c) => slot(c)));
  }

  // Lo que necesitas, en lista (con ícono y cantidad) para los que no leen la cuadrícula
  function necesitas(lista) {
    const cuenta = new Map();
    for (const i of lista) if (i) cuenta.set(i, (cuenta.get(i) || 0) + 1);
    if (!cuenta.size) return null;
    return el("div", { class: "mc-necesitas" }, el("span", { class: "tenue" }, "Necesitas:"),
      [...cuenta].map(([i, n]) => {
        const id = i.startsWith("#") ? (tags[i] || [i])[0] : i;
        return el("a", { class: "mc-ing", href: `#item/${encodeURIComponent(id)}` }, icono(id, 20), `${n > 1 ? n + " × " : ""}${nombre(i)}`);
      }));
  }

  function receta(r) {
    const [estId, estNombre] = ESTACION[r.t] || [r.t, nombre(r.t)];
    const cab = el("div", { class: "mc-cab" }, icono(estId, 24), el("span", {}, estNombre),
      r.de && r.de !== "minecraft" && r.de !== porId.get(r.o[0])?.a ? el("span", { class: "mc-de" }, `receta de ${nombreFuente(r.de)}`) : null);
    let gui, lista = [];
    const [res, cant] = r.o;
    const salida = slot(res, cant, true);
    if (r.p && r.k) {                                     // con forma (mesa de 3×3)
      const filas = r.p.map((f) => f.padEnd(3, " ").slice(0, 3));
      const celdas = [];
      for (let y = 0; y < 3; y++) for (let x = 0; x < 3; x++) {
        const l = (filas[y] || "   ")[x];
        celdas.push(l && l !== " " ? r.k[l] : null);
      }
      lista = celdas;
      gui = [rejilla(celdas), flecha(), salida];
    } else if (["horno", "alto_horno", "ahumador", "fogata"].includes(r.t)) {
      lista = [r.in];
      const fuego = el("span", { class: "mc-fuego", "aria-hidden": "true" });
      gui = [el("div", { class: "mc-horno" }, slot(r.in), fuego, r.t === "fogata" ? null : slot("#minecraft:coals")), flecha(), salida];
    } else if (r.t === "pociones") {
      lista = [r.in, r.re];
      gui = [slot(r.in), mas(), slot(r.re), flecha(), salida];
    } else if (r.t === "herreria") {
      lista = r.g;
      gui = [...r.g.flatMap((g, i) => (i ? [mas(), slot(g)] : [slot(g)])), flecha(), salida];
    } else if (r.t === "cortapiedras" || (r.g && r.g.length === 1)) {
      lista = r.g || [r.in];
      gui = [slot(lista[0]), flecha(), salida];
    } else {                                              // sin forma: se acomodan en la rejilla
      lista = r.g || [];
      gui = [rejilla([...lista]), flecha(), salida];
    }
    return el("div", { class: "mc" }, cab, el("div", { class: "mc-gui" }, gui), necesitas(lista));
  }

  // Una receta de la guía escrita a mano (los JSON de los addons) → el formato del recetario
  function desdeGuia(x) {
    if (!x || typeof x !== "object" || !x.resultado) return null;
    const t = { mesa: "mesa", sin_forma: "sin_forma", horno: "horno", herreria: "herreria", cortadora: "cortapiedras" }[x.tipo] || x.estacion || "mesa";
    const o = [x.resultado.id, x.resultado.cantidad || 1];
    const limpio = (v) => (typeof v === "string" && /^[a-z0-9_.]+:[a-z0-9_./]+$/.test(v) ? v : Array.isArray(v) ? v.find((y) => typeof y === "string") : null);
    if (Array.isArray(x.patron) && x.clave) return { t, p: x.patron, k: Object.fromEntries(Object.entries(x.clave).map(([k, v]) => [k, limpio(v)])), o };
    if (Array.isArray(x.ingredientes)) return { t, g: x.ingredientes.map(limpio).filter(Boolean), o };
    return null;
  }

  // Todas las recetas que dan un item (de su fuente y de las otras que también lo hacen)
  async function recetasDe(id) {
    await Promise.all([cargarIndice(), cargarMinecraft()]);
    const it = item(id);
    if (!it) return [];
    const [propia, u] = await Promise.all([cargarFuente(it.a), cargarUsos()]);
    // cada receta sabe de dónde viene: Minecraft o el addon que la agrega
    let lista = propia.recetas.filter((r) => r.o[0] === id).map((r) => ({ ...r, de: r.f || it.a }));
    for (const f of (u._hechos || {})[id] || []) lista = lista.concat((await cargarFuente(f)).recetas.filter((r) => r.o[0] === id).map((r) => ({ ...r, de: r.f || f })));
    // primero las de Minecraft; dentro, la mesa, luego el horno, luego lo demás
    const orden = { mesa: 0, sin_forma: 1, horno: 2, alto_horno: 3, herreria: 4, pociones: 5 };
    return lista.sort((a, b) => (a.de !== "minecraft") - (b.de !== "minecraft") || (orden[a.t] ?? 6) - (orden[b.t] ?? 6));
  }

  // ======================================================== página de un item
  async function paginaItem(id, vista, semanaDe, porSlug) {
    vista.replaceChildren(el("p", { class: "cargando" }, "Cargando…"));
    await Promise.all([cargarIndice(), cargarMinecraft()]);
    const it = item(id);
    const volver = el("button", { type: "button", class: "volver boton-texto", onclick: () => (history.length > 1 ? history.back() : (location.hash = "")) }, "← Atrás");
    if (!it) {
      vista.replaceChildren(el("div", { class: "detalle" }, volver, el("h1", {}, "No encontré ese item"), el("p", { class: "suave" }, id)));
      return;
    }
    document.title = `${it.n} · Guía · ProyectinesCraft`;
    const [recetas, u, dnd] = await Promise.all([recetasDe(id), cargarUsos(), cargarDonde()]);
    const deAddon = it.a !== "minecraft";
    let desc = null;
    if (deAddon) {          // lo que escribimos del item en la guía del addon (si está)
      const g = await fetch(`datos/addons/${it.a}.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      desc = [...(g?.items || []), ...(g?.bloques || [])].find((x) => typeof x === "object" && x.id === id);
    }
    const sirve = (u[id] || []).filter((x) => porId.has(x));
    const CAT = { herramientas: "Herramientas", combate: "Armas y armadura", comida: "Comida", pociones: "Pociones y magia",
      redstone: "Redstone y transporte", estaciones: "Mesas y cofres", decoracion: "Decoración", colores: "Colores y lana",
      materiales: "Materiales", bloques: "Bloques", varios: "Varios" };
    const origen = deAddon
      ? el("a", { class: "chip", href: `#${it.a}` }, `${porSlug[it.a]?.nombre || it.a}${semanaDe[it.a] ? " · semana " + semanaDe[it.a] : ""}`)
      : el("a", { class: "chip", href: `#mc-${it.c}` }, `Minecraft · ${CAT[it.c] || "Varios"}`);
    vista.replaceChildren(el("div", { class: "detalle" },
      volver,
      el("header", { class: "cabecera item-cab" },
        el("div", { class: "item-grande" }, icono(id, 64)),
        el("div", { class: "item-txt" },
          el("div", { class: "fila" }, origen),
          el("h1", {}, it.n),
          it.e ? el("p", { class: "tenue" }, `En inglés: ${it.e}`) : null)),
      desc?.que_hace ? el("section", { class: "apartado-simple" }, el("h2", {}, "Qué hace"), el("p", {}, desc.que_hace)) : null,
      el("section", { class: "apartado-simple" },
        el("h2", {}, recetas.length > 1 ? `Cómo se hace (${recetas.length} formas)` : "Cómo se hace"),
        recetas.length ? el("div", { class: "recetas" }, recetas.slice(0, 12).map(receta))
          : el("p", { class: "aviso-suave" }, dnd[id] || (desc?.como_conseguir) || "No se craftea: se encuentra en el mundo, se le quita a un mob o se consigue comerciando.")),
      sirve.length ? el("section", { class: "apartado-simple" },
        el("h2", {}, "Para qué sirve"),
        el("p", { class: "suave" }, `Se usa para hacer${sirve.length >= 80 ? " (muchísimas cosas; aquí van 80)" : ""}:`),
        el("div", { class: "rejilla-items" }, sirve.map((x) => tarjetaItem(x)))) : null));
    window.scrollTo(0, 0);
  }

  function tarjetaItem(id) {
    return el("a", { class: "item-mini", href: `#item/${encodeURIComponent(id)}`, title: nombre(id) }, icono(id, 32), el("span", {}, nombre(id)));
  }

  // ======================================================== Minecraft por categorías
  async function categorias() {
    const mc = await cargarMinecraft();
    await cargarIndice();
    return mc.categorias;
  }
  async function paginaCategoria(cat, vista) {
    vista.replaceChildren(el("p", { class: "cargando" }, "Cargando…"));
    const cats = await categorias();
    const c = cats.find((x) => x.id === cat) || cats[0];
    document.title = `${c.nombre} · Minecraft · Guía · ProyectinesCraft`;
    const lista = [...porId.values()].filter((x) => x.a === "minecraft" && x.c === c.id).sort((a, b) => a.n.localeCompare(b.n, "es"));
    const caja = el("div", { class: "rejilla-items" });
    const filtro = el("input", { class: "filtro-lista", type: "search", placeholder: `Filtrar ${lista.length} cosas…` });
    const pintarLista = () => {
      const q = normalizar(filtro.value);
      caja.replaceChildren(...lista.filter((x) => !q || normalizar(x.n + " " + (x.e || "")).includes(q)).map((x) => tarjetaItem(x.id)));
    };
    filtro.addEventListener("input", pintarLista);
    pintarLista();
    const nav = el("nav", { class: "cats", "aria-label": "Categorías de Minecraft" }, cats.map((x) =>
      el("a", { href: `#mc-${x.id}`, "aria-current": x.id === c.id ? "page" : null }, icono(x.icono, 18), " ", x.nombre)));
    vista.replaceChildren(el("div", { class: "detalle" },
      el("a", { class: "volver", href: "#minecraft" }, "← La guía"), nav,
      el("h1", { class: "titulo-tema" }, icono(c.icono, 48), c.nombre),
      el("p", { class: "suave" }, "Toca cualquiera para ver cómo se hace y para qué sirve."),
      filtro, caja));
    window.scrollTo(0, 0);
    const activo = nav.querySelector('[aria-current="page"]');
    if (activo) nav.scrollLeft = activo.offsetLeft - 16;
  }

  // ======================================================== el buscador
  const VACIAS = new Set(["de", "del", "la", "el", "los", "las", "un", "una", "unos", "unas", "para", "con", "y", "en", "a", "al", "mi",
    "que", "como", "hacer", "hago", "hace", "se", "receta", "recetas", "crafteo", "craftear", "craftea", "fabricar", "donde", "consigo",
    "encuentro", "sirve", "quiero", "the", "of", "how", "to", "make", "craft"]);
  function normalizar(s) {
    return String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9ñ]+/g, " ").trim();
  }
  const fichas = (s) => normalizar(s).split(" ").filter((x) => x && !VACIAS.has(x));
  function variantes(t) {                       // plurales: "picos" → "pico", "panes" → "pan"
    const v = [t];
    if (t.length > 4 && t.endsWith("es")) v.push(t.slice(0, -2));
    if (t.length > 3 && t.endsWith("s")) v.push(t.slice(0, -1));
    return v;
  }
  function distancia(a, b, max) {               // Levenshtein con corte (errores de dedo)
    if (Math.abs(a.length - b.length) > max) return max + 1;
    let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      const cur = [i];
      let menor = i;
      for (let j = 1; j <= b.length; j++) {
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) cur[j] = Math.min(cur[j], prev[j - 2] + 1);
        menor = Math.min(menor, cur[j]);
      }
      if (menor > max) return max + 1;
      prev = cur;
    }
    return prev[b.length];
  }
  function parecido(q, e) {
    if (e === q) return 1;
    if (q.length >= 2 && e.startsWith(q)) return 0.85;
    if (e.length >= 3 && q.startsWith(e)) return 0.7;
    if (q.length >= 4 && e.includes(q)) return 0.6;
    if (q.length >= 4) {
      const limite = q.length >= 7 ? 2 : 1;        // palabras largas aguantan 2 letras mal; las cortas, 1
      const d = distancia(q, e, limite);
      if (d === 1) return 0.62;
      if (d === 2 && limite === 2) return 0.45;
    }
    return 0;
  }

  let entradas = null;
  async function prepararBusqueda(extraFijas) {
    if (entradas) return entradas;
    const [, sin, extra] = await Promise.all([cargarIndice(), cargarSinonimos(), cargarExtra()]);
    entradas = extraFijas.map((x) => ({ ...x, f: fichas(x.texto) }));
    for (const it of porId.values()) {
      entradas.push({ tipo: "item", id: it.id, titulo: it.n, sub: it.a === "minecraft" ? "Minecraft" : null, a: it.a, href: `#item/${encodeURIComponent(it.id)}`,
        comun: it.a === "minecraft" && ["materiales", "herramientas", "estaciones", "combate", "comida"].includes(it.c),
        f: fichas(`${it.n} ${it.e || ""} ${it.id.split(":").pop().replace(/_/g, " ")}`), largo: it.n.length, en: normalizar(it.e || "") });
    }
    for (const [tipo, n, slug, ancla] of extra) entradas.push({ tipo, titulo: n, a: slug, href: `#${slug}/${ancla}`, f: fichas(n), largo: n.length });
    return entradas;
  }

  function alternativas(q) {                    // la búsqueda tal cual + con cada sinónimo que aplique
    const nq = normalizar(q);
    const alts = [nq];
    for (const [k, v] of Object.entries(sinonimos || {})) {
      if (k.startsWith("_")) continue;
      const nk = normalizar(k);
      const re = new RegExp(`(^| )${nk.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}( |$)`);
      if (re.test(nq)) for (const t of v) alts.push(nq.replace(re, ` ${normalizar(t)} `).trim());
    }
    return [...new Set(alts)].map((a) => fichas(a)).filter((f) => f.length);
  }

  async function buscar(q, extraFijas, limite = 24) {
    const lista = await prepararBusqueda(extraFijas);
    const alts = alternativas(q);
    if (!alts.length) return [];
    const res = [];
    for (const e of lista) {
      let mejor = 0;
      for (const qf of alts) {
        let suma = 0, fallas = 0;
        for (const t of qf) {
          let p = 0;
          for (const v of variantes(t)) for (const ef of e.f) p = Math.max(p, parecido(v, ef));
          if (p === 0) fallas++;
          suma += p;
        }
        if (fallas > (qf.length >= 3 ? 1 : 0)) continue;
        let s = suma / qf.length - fallas * 0.2;
        const titulo = normalizar(e.titulo), junto = qf.join(" ");
        if (titulo === junto || e.en === junto) s += 0.5;
        else if (titulo.startsWith(junto) || (e.en && e.en.startsWith(junto))) s += 0.25;
        s -= Math.min(e.f.length, 12) * 0.012;           // los nombres cortos (más generales) primero
        if (e.tipo === "seccion" || e.tipo === "addon") s += 0.08;
        if (e.a === "minecraft") s += 0.06;
        if (e.comun) s += 0.06;
        mejor = Math.max(mejor, s);
      }
      if (mejor > 0.3) res.push([mejor, e]);
    }
    res.sort((a, b) => b[0] - a[0] || a[1].largo - b[1].largo);
    const vistos = new Set();
    return res.filter(([, e]) => !vistos.has(e.href) && vistos.add(e.href)).slice(0, limite).map(([, e]) => e);
  }

  // ======================================================== catálogo de un addon: TODO lo que trae, con su ícono
  async function catalogo(slug) {
    await cargarIndice();
    const rec = await cargarFuente(slug);
    const hechos = new Set(rec.recetas.map((r) => r.o[0]));
    const todos = [...porId.values()].filter((x) => x.a === slug).sort((a, b) => a.n.localeCompare(b.n, "es"));
    return { craftea: todos.filter((x) => hechos.has(x.id)), otros: todos.filter((x) => !hechos.has(x.id)) };
  }
  function rejillaConFiltro(grupos) {     // grupos: [[título, [items]]]
    const total = grupos.reduce((n, [, l]) => n + l.length, 0);
    const caja = el("div", { style: { display: "grid", gap: "14px" } });
    const filtro = el("input", { class: "filtro-lista", type: "search", placeholder: `Filtrar ${total} cosas…` });
    const pintarGrupos = () => {
      const q = normalizar(filtro.value);
      caja.replaceChildren(...grupos.flatMap(([titulo, lista]) => {
        const ver = lista.filter((x) => !q || normalizar(`${x.n} ${x.e || ""}`).includes(q));
        if (!ver.length) return [];
        return [el("h3", {}, `${titulo} (${ver.length})`), el("div", { class: "rejilla-items" }, ver.slice(0, 400).map((x) => tarjetaItem(x.id)))];
      }));
    };
    filtro.addEventListener("input", pintarGrupos);
    pintarGrupos();
    return el("div", { style: { display: "grid", gap: "12px" } }, total > 12 ? filtro : null, caja);
  }

  // El ícono que representa a un addon: el que dice la guía, o si ese no tiene imagen, el primero que sí tenga
  function iconoAddon(slug, preferido, tam = 32) {
    let id = preferido;
    if (!porId.get(id) || porId.get(id).i < 0) {
      for (const x of porId.values()) if (x.a === slug && x.i >= 0) { id = x.id; break; }
    }
    return icono(id || preferido || "", tam);
  }
  const cuantos = (slug) => { let n = 0; for (const x of porId.values()) if (x.a === slug) n++; return n; };

  return { iconoAddon, cuantos, catalogo, rejillaConFiltro, setFuentes: (m) => { nombresFuente = m; }, cargarIndice, cargarMinecraft, cargarFuente, icono, receta, desdeGuia, recetasDe, paginaItem, paginaCategoria,
    categorias, buscar, tarjetaItem, item, nombre, normalizar };
})();
