// comun.js — lo que comparten las páginas: leer la temporada y saber en qué semana vamos.
// La semana se calcula IGUAL que scripts/temporada.py (semana_por_fecha): con la fecha de CDMX,
// antes de `inicio` es la 0 y cada lunes sube 1. Así la página se actualiza sola, sin volver a publicarla.

const ZC = (() => {
  const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre"];
  const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

  // "Hoy" en CDMX como fecha sin hora (UTC a medianoche, para poder restar días sin líos de horario)
  function hoyEn(zona) {
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: zona, year: "numeric", month: "2-digit", day: "2-digit" })
      .formatToParts(new Date()).map((x) => [x.type, x.value]));
    return Date.UTC(+p.year, +p.month - 1, +p.day);
  }
  const fecha = (iso) => { const [a, m, d] = iso.split("-").map(Number); return Date.UTC(a, m - 1, d); };
  const DIA = 86400000;

  function semanaActual(t) {
    const dias = Math.round((hoyEn(t.temporada.zona) - fecha(t.temporada.inicio)) / DIA);
    const porFecha = dias < 0 ? 0 : Math.floor(dias / 7) + 1;
    // semana_minima: la que ya está abierta en el server aunque la fecha diga menos (config/web.toml)
    return Math.min(Math.max(porFecha, t.temporada.semana_minima || 0), t.semanas.length);
  }
  // Día (UTC a medianoche) en que abre la semana n
  const abreSemana = (t, n) => fecha(t.temporada.inicio) + (n - 1) * 7 * DIA;
  function diasPara(t, n) { return Math.round((abreSemana(t, n) - hoyEn(t.temporada.zona)) / DIA); }
  function bonita(ms, conDia = true) {
    const d = new Date(ms);
    return (conDia ? DIAS[d.getUTCDay()] + " " : "") + d.getUTCDate() + " de " + MESES[d.getUTCMonth()];
  }
  function cuandoAbre(t, n) {
    const faltan = diasPara(t, n);
    if (faltan <= 0) return "abierta";
    if (faltan === 1) return "mañana";
    return faltan < 7 ? `en ${faltan} días · ${bonita(abreSemana(t, n))}` : bonita(abreSemana(t, n));
  }

  let cache = null;
  async function temporada(base = "") {
    if (!cache) cache = fetch(base + "datos/temporada.json").then((r) => r.json());
    return cache;
  }

  // Crear elementos sin innerHTML (todo el texto pasa como texto: nada se interpreta como HTML)
  function el(tag, attrs = {}, ...hijos) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "style" && typeof v === "object") {
        for (const [p, x] of Object.entries(v)) p.startsWith("--") ? e.style.setProperty(p, x) : (e.style[p] = x);
      }
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const h of hijos.flat()) if (h !== null && h !== undefined && h !== false) e.append(h.nodeType ? h : String(h));
    return e;
  }

  // Cómo se llama y qué es cada tipo de evento de config/temporada.toml (uno nuevo sale con su id)
  const EVENTOS = {
    concurso: { nombre: "Concurso de construcción", que: (e, m) => `Tema: “${e.tema}”. Se vota ${e.votacion.join(" y ")} desde la brújula. Premios: ${e.premios.join(" / ")} ${m}.` },
    noche_boss: { nombre: "Noche de boss", que: (e, m) => `Viajan a la arena y le pegan entre todos. ${e.premio} ${m} para cada quien que le pegó.` },
    invasion: { nombre: "La invasión", que: (e, m) => `Oleada 1 y oleada final. ${e.premio} ${m} al terminar.` },
    lluvia_lucky: { nombre: "Lluvia de lucky blocks", que: (e) => `Les caen ${e.cantidad || ""} lucky blocks a todos los que estén conectados. Justo antes de los eventos grandes.` },
  };
  const evento = (e, moneda) => {
    const x = EVENTOS[e.tipo];
    return { nombre: x ? x.nombre : e.tipo.replace(/_/g, " "), que: x ? x.que(e, moneda) : "" };
  };

  return { semanaActual, abreSemana, diasPara, bonita, cuandoAbre, temporada, el, evento, MESES };
})();
