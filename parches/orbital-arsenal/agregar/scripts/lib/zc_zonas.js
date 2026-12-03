// @ts-check
// ===== Parche de ProyectinesCraft (no es del autor original) =====
// Zonas protegidas que el plugin de Endstone publica en el scoreboard "zc_zonas".
// Truco: Python (Endstone) y JavaScript (este addon) no pueden hablarse directo,
// pero los DOS pueden leer los scoreboards. Cada zona es un "jugador falso" llamado
// "x0,y0,z0,x1,y1,z1" (esquinas inclusivas). Se relee cada 5 s (100 ticks).
import { world, system } from "@minecraft/server";

/** @type {number[][]} */ let zonas = [];
let leidoEn = -1e9;

function leer() {
  if (system.currentTick - leidoEn < 100) return zonas;
  leidoEn = system.currentTick;
  /** @type {number[][]} */ const nuevas = [];
  try {
    const obj = world.scoreboard.getObjective("zc_zonas");
    if (obj) for (const p of obj.getParticipants()) {
      const n = p.displayName.split(",").map(Number);
      if (n.length === 6 && n.every(Number.isFinite)) nuevas.push(n);
    }
  } catch (e) { }
  zonas = nuevas;
  return zonas;
}

/** ¿Este bloque cae dentro de alguna zona protegida? */
export function enZona(/** @type {number} */ x, /** @type {number} */ y, /** @type {number} */ z) {
  x = Math.floor(x); y = Math.floor(y); z = Math.floor(z);
  for (const [a, b, c, d, e, f] of leer()) {
    if (x >= a && x <= d && y >= b && y <= e && z >= c && z <= f) return true;
  }
  return false;
}

/**
 * Le resta TODAS las zonas a una caja [x1,y1,z1,x2,y2,z2] (inclusiva).
 * Devuelve las cajas que quedan, ninguna de las cuales toca una zona.
 * @param {number[]} caja @returns {number[][]}
 */
export function restarZonas(caja) {
  let piezas = [caja];
  for (const z of leer()) {
    /** @type {number[][]} */ const siguientes = [];
    for (const p of piezas) siguientes.push(...restar(p, z));
    piezas = siguientes;
  }
  return piezas;
}

/**
 * Caja menos caja = hasta 6 cajas. Se corta eje por eje:
 * primero lo que sobra a los lados en X, luego (dentro del rango X de la zona) lo que sobra
 * arriba/abajo en Y, y al final (dentro de X e Y) lo que sobra en Z. Lo que queda DENTRO se tira.
 * @param {number[]} p @param {number[]} z @returns {number[][]}
 */
function restar(p, z) {
  const [x1, y1, z1, x2, y2, z2] = p, [a, b, c, d, e, f] = z;
  if (x2 < a || x1 > d || y2 < b || y1 > e || z2 < c || z1 > f) return [p]; // ni se tocan
  /** @type {number[][]} */ const out = [];
  if (x1 < a) out.push([x1, y1, z1, a - 1, y2, z2]);
  if (x2 > d) out.push([d + 1, y1, z1, x2, y2, z2]);
  const ix1 = Math.max(x1, a), ix2 = Math.min(x2, d);
  if (y1 < b) out.push([ix1, y1, z1, ix2, b - 1, z2]);
  if (y2 > e) out.push([ix1, e + 1, z1, ix2, y2, z2]);
  const iy1 = Math.max(y1, b), iy2 = Math.min(y2, e);
  if (z1 < c) out.push([ix1, iy1, z1, ix2, iy2, c - 1]);
  if (z2 > f) out.push([ix1, iy1, f + 1, ix2, iy2, z2]);
  return out;
}

/** true si la caja quedó intacta (no tocaba ninguna zona). @param {number[]} caja @param {number[][]} piezas */
export function intacta(caja, piezas) {
  return piezas.length === 1 && piezas[0].every((v, i) => v === caja[i]);
}
