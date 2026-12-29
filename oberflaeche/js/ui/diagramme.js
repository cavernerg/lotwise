// Diagramme als SVG. Farben über Klassen (s1, s2, s3, neutral), nie über style-Attribute.
import { el, ersetze, svg } from '../dom.js';
import { ttWeg, ttZeigen } from './tooltip.js';
import { VERBORGEN, datum } from '../format.js';
import { T } from '../texte.js';
import { leereAnsicht } from './bausteine.js';

const MONAT = () => T.format.monatKurz;
const ord = s => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)) / 864e5;
// viertel: auch 2,5, 25 und 250 sind erlaubt
function schritt(x, viertel) { const p = Math.pow(10, Math.floor(Math.log10(x || 1))), f = x / p; return (f <= 1 ? 1 : f <= 2 ? 2 : viertel && f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; }

// Beschriftungen [y, …] der Höhe nach ordnen und auf mindestens d Abstand schieben (Zahl oder d(obere, untere)); die unterste bleibt über max
export function abstandHalten(l, d, max) {
  const abstand = typeof d === 'function' ? d : () => d;
  l.sort((a, b) => a[0] - b[0]);
  for (let i = 1; i < l.length; i++) l[i][0] = Math.max(l[i][0], l[i - 1][0] + abstand(l[i - 1], l[i]));
  for (let i = l.length - 1, grenze = max; i >= 0; i--) { l[i][0] = Math.min(l[i][0], grenze); if (i) grenze = l[i][0] - abstand(l[i - 1], l[i]); }
  return l;
}
// Ein Name in höchstens zwei Zeilen zu je platz Zeichen, umbrochen am Leerzeichen, sonst nach einem Bindestrich; was dann noch fehlt, ersetzt „…“
export function zweiZeilen(t, platz) {
  const kurz = s => s.length > platz ? s.slice(0, platz - 1).trimEnd() + '…' : s;
  if (t.length <= platz) return [t];
  let i = t.lastIndexOf(' ', platz);
  if (t[i + 1] === '%') i = t.lastIndexOf(' ', i - 1);          // „2,5 %“ bleibt zusammen
  const j = t.lastIndexOf('-', platz - 1);
  return i > 0 ? [t.slice(0, i), kurz(t.slice(i + 1))] : j > 0 ? [t.slice(0, j + 1), kurz(t.slice(j + 1))] : [kurz(t)];
}
// Flächen zwischen zwei Reihen, getrennt an jedem Schnittpunkt: [{ plus, punkte: [[i, wert], …] }], plus: a liegt über b
export function flaechen(a, b) {
  const aus = []; let oben = [], unten = [], plus = null;
  const zu = () => { if (oben.length > 1) aus.push({ plus, punkte: [...oben, ...unten.reverse()] }); oben = []; unten = []; plus = null; };
  for (let i = 0; i < a.length; i++) {
    if (a[i] == null || b[i] == null) { zu(); continue; }
    const diff = a[i] - b[i];
    if (plus != null && diff && (diff > 0) !== plus) {   // Schnittpunkt zwischen i-1 und i
      const [j, va] = oben[oben.length - 1], vb = unten[unten.length - 1][1], t = (va - vb) / ((va - vb) - diff), x = j + t * (i - j), v = va + t * (a[i] - va);
      oben.push([x, v]); unten.push([x, v]); zu(); oben.push([x, v]); unten.push([x, v]);
    }
    if (plus == null && diff) plus = diff > 0;
    oben.push([i, a[i]]); unten.push([i, b[i]]);
  }
  zu();
  return aus.filter(f => f.plus != null);
}

// Stützstellen einer Reihe: Stücke ohne Lücke (null trennt), je Schritt von 2k Tagen der kleinste und der größte Wert,
// dazu Anfang und Ende. So fehlt auch bei vielen Tagen weder der höchste noch der tiefste.
export function stuetzen(werte, k = 1) {
  const aus = [], n = werte.length;
  for (let a = 0; a < n; a++) {
    if (werte[a] == null) continue;
    let e = a; while (e + 1 < n && werte[e + 1] != null) e++;
    const l = [a];
    for (let i = a + 1; i < e; i += 2 * k) {
      let lo = i, hi = i;
      for (let j = i + 1; j < Math.min(e, i + 2 * k); j++) { if (werte[j] < werte[lo]) lo = j; if (werte[j] > werte[hi]) hi = j; }
      l.push(Math.min(lo, hi)); if (lo !== hi) l.push(Math.max(lo, hi));
    }
    if (e > a) l.push(e);
    aus.push(l); a = e;
  }
  return aus;
}
// Die Linie mit dem kleinsten Abstand zu y (hoehen: je Linie ihre Höhe oder null). Die bisherige bleibt, bis eine andere
// um mehr als 3 px näher liegt, sonst springt das Bild im Gedränge bei jeder Bewegung. -1: an diesem Tag gibt es keine.
export function naechste(hoehen, y, bisher = -1) {
  let best = -1;
  hoehen.forEach((h, i) => { if (h != null && (best < 0 || Math.abs(h - y) < Math.abs(hoehen[best] - y))) best = i; });
  return best >= 0 && hoehen[bisher] != null && Math.abs(hoehen[bisher] - y) <= Math.abs(hoehen[best] - y) + 3 ? bisher : best;
}

// Platz links für die längste Zahl der Achse und 8 px Abstand: Sie ragte sonst am Handy über den Rand der Kachel
let STIFT;   // misst in der Schrift der Achse: Auf manchen Geräten läuft sie ein Fünftel breiter
function textBreite(t) {
  STIFT ||= document.createElement('canvas').getContext('2d');
  const s = getComputedStyle(document.documentElement);
  STIFT.font = `400 ${s.getPropertyValue('--g6')} ${s.getPropertyValue('--z')}`;
  return Math.max(STIFT.measureText(t).width, String(t).length * 6.2);
}
const randLinks = texte => Math.ceil(Math.max(0, ...texte.map(textBreite))) + 8;
// Achsen, Gitter und Jahre, gemeinsam für linien() und vieleLinien(). rechts(W, eng): Rand für die Namen am Linienende.
// Mit o.unterNull liegt die kräftige Linie bei null statt am unteren Rand, und null ist auch bei lauter negativen Werten im Bild.
function grundbild(box, o, werte, rechts) {
  const W = Math.max(260, box.clientWidth || 600), H = o.hoehe || 260, eng = W < 500;
  const n = o.x.length;
  let lo = Infinity, hi = -Infinity;
  for (const w of werte) for (const v of w) if (v != null) { if (v < lo) lo = v; if (v > hi) hi = v; }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  if (o.null || o.unterNull) lo = Math.min(0, lo);
  if (o.unterNull) hi = Math.max(0, hi);
  let st = schritt((hi - lo) / (H < 200 ? 3 : H < 350 ? 4 : 6) || 1);
  // Der Abstand wächst, bis keine zwei Zahlen gleich heißen: Sonst wären sie gröber gerundet, als ihre Linien liegen. Verborgene Beträge heißen alle gleich
  const zuFein = s => [0, 1, 2].some(i => { const v = (Math.floor(lo / s) + i) * s; return o.fmt(v) === o.fmt(v + s); });
  for (let i = 0; i < 8 && !VERBORGEN.an && zuFein(st); i++) st = schritt(st * 1.5);
  const y0 = Math.floor(lo / st) * st, y1 = o.unterNull && lo < 0 ? Math.ceil(hi / st) * st + 0 : Math.ceil(hi / st) * st || st;
  // unter null reicht das Bild nur so weit wie die Linie, wenn bis zur nächsten Zahl der Achse viel leer bliebe
  const boden = o.unterNull && lo - y0 > st * .4 ? lo - st * .06 : y0;
  const zahlen = []; for (let v = boden > y0 ? y0 + st : y0; v <= y1 + st / 2; v += st) zahlen.push(o.unterNull && Math.abs(v) < st / 2 ? 0 : v);   // ohne Rundungsrest, sonst stünde dort „−0,0 %“
  // Lange Zahlen der Achse wie „20,0 Mio. €“ bekommen ihren Platz, statt über den Rand der Kachel zu ragen (gemessen, nicht geschätzt)
  const m = { l: Math.max(eng ? 44 : 58, randLinks(zahlen.map(v => o.fmt(v)))), r: rechts(W, eng), t: 10, b: 26 };
  const X = i => m.l + (n <= 1 ? 1 : i / (n - 1)) * (W - m.l - m.r), Y = v => m.t + (1 - (v - boden) / ((y1 - boden) || 1)) * (H - m.t - m.b);
  const g = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, 'aria-hidden': 'true' });
  const kraeftig = o.unterNull ? 0 : y0;
  for (const v of zahlen) {
    g.append(svg('line', { class: v === kraeftig ? 'achse' : 'gitter', x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }),
      svg('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end', class: o.achse }, o.fmt(v)));
  }
  const jahre = n > 1 ? (ord(o.x[n - 1]) - ord(o.x[0])) / 365 : 0;
  let letzt = -99;
  for (let i = 1; i < n; i++) {
    const a = o.x[i - 1], b = o.x[i]; let lab = null;
    if (jahre > 2.2) { if (a.slice(0, 4) !== b.slice(0, 4)) { const y = +b.slice(0, 4); if (!eng || jahre < 6 || y % 2 === 0) lab = b.slice(0, 4); } }
    else if (a.slice(5, 7) !== b.slice(5, 7) && (jahre > 1 ? +b.slice(5, 7) % 3 === 1 : true)) lab = MONAT()[+b.slice(5, 7) - 1] + (b.slice(5, 7) === '01' || jahre <= 1 ? ' ' + b.slice(2, 4) : '');
    if (lab && X(i) - letzt > Math.max(34, lab.length * 6.2 + 6)) {
      g.append(svg('line', { class: 'achse', x1: X(i), x2: X(i), y1: H - m.b, y2: H - m.b + 4 }), svg('text', { x: X(i), y: H - 8, 'text-anchor': 'middle' }, lab));
      letzt = X(i);
    }
  }
  return { W, H, eng, m, n, X, Y, y0: boden, g };
}
const pfadAus = (werte, k, X, Y) => stuetzen(werte, k).map(l => 'M' + l.map(i => X(i).toFixed(1) + ' ' + Y(werte[i]).toFixed(1)).join('L') + (l.length > 1 ? '' : werte.length > 1 ? 'h0' : 'm-10 0h10')).join('');   // ein einzelner Tag ist ein Punkt; hat das ganze Bild nur einen, ein kurzer Strich
// Stricharten der angehefteten Linien, Strich und Lücke im Wechsel, gemessen entlang der Zeit und nicht entlang der Linie: Eine Linie, die jeden
// Tag auf und ab geht, ist viel länger als breit, und das Muster des Browsers (stroke-dasharray) zerfiele in Krümel.
const HEFT = [[22, 6], [3, 4], [16, 4, 3, 4], [8, 5]];
const strichPfad = (werte, k, X, Y, muster) => stuetzen(werte, k).map(l => {
  if (l.length < 2) return '';
  const f = v => v.toFixed(1), P = l.map(i => [X(i), Y(werte[i])]);
  let d = 'M' + P[0].map(f).join(' '), an = true, nr = 0, ende = P[0][0] + muster[0];
  for (let i = 1; i < P.length; i++) {
    const [xa, ya] = P[i - 1], [x, y] = P[i];
    while (x > ende) {
      d += (an ? 'L' : 'M') + f(ende) + ' ' + f(ya + (y - ya) * (ende - xa) / (x - xa));
      an = !an; ende += muster[++nr % muster.length];
    }
    if (an) d += 'L' + f(x) + ' ' + f(y);
  }
  return d;
}).join('');
// Dieselbe Strichart als kurzes Stück neben dem Namen in der Liste; nr ab 0
export const strichProbe = nr => svg('svg', { viewBox: '0 0 64 6', 'aria-hidden': 'true' }, svg('line', { class: 'ln-heft-' + (nr + 1), x1: 0, x2: 64, y1: 3, y2: 3, 'stroke-dasharray': HEFT[nr].join(' ') }));
function marke(mk, x, y, unten) {
  if (mk.form === 'auf') return svg('path', { class: 'marke-auf', d: `M${x} ${y + 5}l-5 9h10z` });
  if (mk.form === 'ab') return svg('path', { class: 'marke-ab', d: `M${x} ${y - 5}l-5 -9h10z` });
  if (mk.form === 'hier') return svg('circle', { class: 'marke-hier', cx: x, cy: y, r: 5 });
  return svg('circle', { class: 'marke-punkt', cx: x, cy: unten - 5, r: 3 });
}
// Der Tag, zu dem eine Taste führt; null: keine Taste des Fadenkreuzes
function tagZurTaste(e, akt, n) {
  const sch = { ArrowLeft: -5, ArrowRight: 5, PageUp: -21, PageDown: 21 }[e.key];
  if (sch) return Math.max(0, Math.min(n - 1, akt + sch * (e.shiftKey ? 4 : 1)));
  return e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : null;
}

// Liniendiagramm mit Fadenkreuz (Maus, Pfeile, Bild auf/ab, Pos1/Ende).
// o = {x:[iso], reihen:[{name, werte, farbe, ende, breite}], fmt, achse (Klasse der Achsenbeschriftung), hoehe, rechts, null, marken:[{i, form: auf, ab, hier (Punkt auf der Linie), sonst Punkt auf der Achse}], tip(i),
//   flaeche:{oben, unten, name} (Nummern zweier Reihen: Fläche dazwischen, blau wo oben über unten liegt, sonst rot; name an ihrem Ende; ohne unten: Fläche bis zur Nulllinie),
//   unterNull: für Bilder mit Werten unter null: kräftige Linie bei null, null immer im Bild, Lücken bleiben Lücken, der höchste und der tiefste Tag fehlen nie}
export function linien(box, o) {
  let schmal = false;
  const { W, H, eng, m, n, X, Y, y0, g } = grundbild(box, o, o.reihen.map(r => r.werte), (W, eng) => {
    const namen = [...o.reihen.map(r => r.ende), !eng && o.flaeche && o.flaeche.name].filter(Boolean), breit = Math.max(0, ...namen.map(x => x.length * 7.4 + 14));   // Platz für die längste Beschriftung am Linienende
    schmal = eng && breit > W * .22;                          // kurze Namen („Papier“, „Index“) stehen auch am Handy neben dem Bild
    return o.rechts ?? (schmal ? 8 : eng ? breit : Math.max(72, breit));
  });
  const k = Math.max(1, Math.floor(n / (W * 1.2))), endY = [];
  if (o.flaeche) {
    const a = o.reihen[o.flaeche.oben].werte, b = o.flaeche.unten == null ? a.map(() => 0) : o.reihen[o.flaeche.unten].werte;
    for (const f of flaechen(a, b)) g.append(svg('path', { class: f.plus ? 'fl-plus' : 'fl-minus', d: 'M' + f.punkte.map(([i, v]) => X(i).toFixed(1) + ' ' + Y(v).toFixed(1)).join('L') + 'Z' }));
    if (o.flaeche.name && !eng && a[n - 1] != null && b[n - 1] != null) endY.push([(Y(a[n - 1]) + Y(b[n - 1])) / 2, o.flaeche.name, X(n - 1)]);
  }
  for (const r of o.reihen) {
    let d = '', last = null;
    if (o.unterNull) { d = pfadAus(r.werte, k, X, Y); last = r.werte.findLastIndex(v => v != null); }
    else for (let i = 0; i < n; i += (i + k < n ? k : Math.max(1, n - 1 - i))) {
      const v = r.werte[i]; if (v == null) continue;
      d += (d ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1); last = i; if (i === n - 1) break;
    }
    if (r.werte[n - 1] != null && last !== n - 1) { d += 'L' + X(n - 1).toFixed(1) + ' ' + Y(r.werte[n - 1]).toFixed(1); last = n - 1; }
    if (!d) continue;
    g.append(svg('path', { class: 'ln-' + r.farbe, d, 'stroke-width': r.breite || 2 }));
    if (r.ende && last != null) endY.push([Y(r.werte[last]), r.ende, X(last)]);
  }
  abstandHalten(endY, 16, H - m.b);
  // schmal: rechts ist kein Platz, der Name steht am Ende seiner Linie im Bild, der obere darüber, der untere darunter
  endY.sort((a, b) => a[0] - b[0]).forEach(([y, t, x], i) => g.append(schmal ? svg('text', { class: 'ende', x, y: i ? Math.min(y + 16, H - m.b - 4) : Math.max(y - 8, m.t + 8), 'text-anchor': 'end' }, t)
    : svg('text', { class: 'ende', x: x + 8, y: y + 4 }, t)));
  for (const mk of o.marken || []) {
    const v = o.reihen[0].werte[mk.i]; if (v != null) g.append(marke(mk, X(mk.i), Y(v), Y(y0)));
  }
  const da = o.titel ? o.reihen[0].werte.flatMap((v, i) => v == null ? [] : [i]) : [];
  if (da.length) box.setAttribute('aria-label', T.bild.linien(o.titel, datum(o.x[da[0]]), datum(o.x[da[da.length - 1]]), ...(VERBORGEN.an ? [] : [da[0], da[da.length - 1]].map(i => o.wert(o.reihen[0].werte[i])))));
  const kreuz = svg('line', { class: 'kreuz', y1: m.t, y2: H - m.b });
  const punkte = o.reihen.map(r => svg('circle', { class: 'pt-' + r.farbe, r: 4 }));
  const hov = svg('g', { visibility: 'hidden' }, kreuz, punkte);
  g.append(hov, svg('rect', { x: m.l, y: 0, width: Math.max(0, W - m.l - m.r), height: H, fill: 'transparent' }));
  ersetze(box, g);
  let akt = n - 1;
  function zeige(i, cx, cy) {
    akt = i; hov.setAttribute('visibility', 'visible');
    const x = X(i); kreuz.setAttribute('x1', x); kreuz.setAttribute('x2', x);
    punkte.forEach((c, j) => { const v = o.reihen[j].werte[i]; c.setAttribute('cx', x); c.setAttribute('cy', v == null ? -99 : Y(v)); });
    const rb = g.getBoundingClientRect();
    ttZeigen(cx ?? rb.left + x * rb.width / W, cy ?? rb.top + 20, o.tip(i));
  }
  g.addEventListener('pointermove', e => {
    const rb = g.getBoundingClientRect(), x = (e.clientX - rb.left) * W / rb.width;
    zeige(Math.max(0, Math.min(n - 1, Math.round((x - m.l) / (W - m.l - m.r) * (n - 1)))), e.clientX, e.clientY);
  });
  const weg = () => { hov.setAttribute('visibility', 'hidden'); ttWeg(); };
  g.addEventListener('pointerleave', weg);
  box.onkeydown = e => {
    const i = tagZurTaste(e, akt, n);
    if (i != null) { e.preventDefault(); zeige(i); }
    else if (e.key === 'Escape') { e.stopPropagation(); weg(); }
  };
  box.onblur = weg;
}

// Bis zu 50 Linien auf einmal, eine davon hervorgehoben. Linien unterscheiden sich über Stärke, Strichart und Namen, nie über Farbe.
// o = {x:[iso], linien:[{schluessel, name, werte, marken:[{i, form}] (nur an der ausgewählten), gesamt (true: „Alles zusammen“)}], index:{name, werte}|null,
//   gewaehlt: schluessel|null, geheftet:[schluessel] (höchstens vier), fmt, hoehe, titel und wert(v) für den Vorlesetext,
//   tip(i, schluessel|null): Blase zum Tag i; schluessel ist die hervorgehobene Linie, sonst die ausgewählte, und null, wenn sie an dem Tag keinen Wert hat,
//   beiHervor(schluessel|null): Maus oder Tasten im Bild haben eine andere Linie hervorgehoben, beiWahl(schluessel|null): Klick oder Eingabe, null hebt die Wahl auf}
// Gibt { hervor(schluessel|null) } zurück: hebt eine Linie von außen hervor, ohne Blase und ohne beiHervor. Die Wahl zeichnet das Bild nicht selbst um:
// Wer ruft, zeichnet neu, denn die Indexlinie wechselt mit. Fadenkreuz und hervorgehobene Linie bleiben dabei stehen, solange die Box dieselbe ist.
const STAND = new WeakMap();
export function vieleLinien(box, o) {
  const heft = (o.geheftet || []).slice(0, 4), rolle = l => l.schluessel === o.gewaehlt ? 'wahl' : heft.includes(l.schluessel) ? 'heft-' + (heft.indexOf(l.schluessel) + 1) : l.gesamt ? 'gesamt' : 'viele';
  // Der Rand richtet sich nach allen Namen, damit das Bild beim Hervorheben nicht springt; lange Namen stehen in zwei Zeilen, ganz stehen sie in Liste und Blase
  const zeilen = (l, W) => zweiZeilen(l.name, Math.floor((Math.max(72, W * .26) - 14) / 7.4)), breite = z => Math.max(...z.map(t => t.length)) * 7.4;
  const { W, H, m, n, X, Y, y0, g } = grundbild(box, { hoehe: 420, ...o, unterNull: true }, [...o.linien, o.index].filter(Boolean).map(l => l.werte),
    W => Math.max(72, ...[...o.linien, o.index].filter(Boolean).map(l => breite(zeilen(l, W)) + 14)));
  const k = Math.max(1, Math.floor(n / (W * 1.2))), hinten = svg('g'), vorn = svg('g'), oben = svg('g'), zeichen = svg('g'), namen = svg('g');
  const alle = o.linien.map(l => ({ ...l, rolle: rolle(l), d: pfadAus(l.werte, k, X, Y), strich: rolle(l).startsWith('heft') && strichPfad(l.werte, k, X, Y, HEFT[+rolle(l).slice(5) - 1]), letzter: l.werte.findLastIndex(v => v != null) }));
  const index = o.index && { ...o.index, letzter: o.index.werte.findLastIndex(v => v != null) };
  if (alle.length > 20) hinten.classList.add('dicht');
  const hof = d => svg('path', { class: 'ln-hof', d });          // heller Saum: hält eine wichtige Linie im Gedränge frei
  for (const l of alle) {
    l.pfad = svg('path', { class: 'ln-' + l.rolle, d: l.strich || l.d, 'data-schluessel': l.schluessel });
    if (l.rolle === 'viele') hinten.append(l.pfad);
  }
  vorn.append(svg('line', { class: 'achse', x1: m.l, x2: W - m.r, y1: Y(0), y2: Y(0) }));   // null bleibt auch über vielen Linien zu sehen
  // alle Säume zuerst: So schneidet keine wichtige Linie eine andere an, nur die gewöhnlichen treten zurück
  if (index) vorn.append(hof(pfadAus(index.werte, k, X, Y)));
  for (const l of alle) if (l.rolle !== 'viele') vorn.append(hof(l.d));
  if (index) vorn.append(svg('path', { class: 'ln-index', d: pfadAus(index.werte, k, X, Y) }));
  for (const r of ['gesamt', 'heft', 'wahl']) for (const l of alle) if (l.rolle.startsWith(r)) {
    vorn.append(l.pfad);
    if (r === 'wahl') for (const mk of l.marken || []) if (l.werte[mk.i] != null) zeichen.append(marke(mk, X(mk.i), Y(l.werte[mk.i]), Y(y0)));
  }
  const gewaehlt = alle.find(l => l.rolle === 'wahl'), nenn = gewaehlt || alle.find(l => l.gesamt);
  const erster = nenn ? nenn.werte.findIndex(v => v != null) : -1;
  box.tabIndex = 0; box.setAttribute('role', 'img');
  if (erster < 0) box.setAttribute('aria-label', o.titel || '');
  else box.setAttribute('aria-label', T.bild.linien([o.titel, nenn.name].filter(Boolean).join(': '), datum(o.x[erster]), datum(o.x[nenn.letzter]), ...(VERBORGEN.an ? [] : [erster, nenn.letzter].map(i => (o.wert || o.fmt)(nenn.werte[i])))));
  const kreuz = svg('line', { class: 'kreuz', y1: m.t, y2: H - m.b }), punkte = svg('g'), hov = svg('g', { visibility: 'hidden' }, kreuz, punkte);
  g.append(hinten, vorn, oben, zeichen, namen, hov, svg('rect', { x: m.l, y: 0, width: Math.max(0, W - m.l - m.r), height: H, fill: 'transparent' }));
  ersetze(box, g);

  let hell = null, akt = n - 1, blase = null;                   // hervorgehobene Linie, Tag des Fadenkreuzes, Ort der Blase (null: keine offen)
  function benennen() {
    const mit = [...alle.filter(l => l.rolle !== 'viele' || l === hell), index].filter(l => l && l.letzter >= 0);
    const l = mit.map(z => [Y(z.werte[z.letzter]), zeilen(z, W), X(z.letzter) + 8]);
    // Namen am rechten Rand halten Abstand; endet eine Linie früher, steht ihr Name dort und weicht nur seinesgleichen
    const breit = z => z[2] + breite(z[1]) > W - m.r, abstand = (a, b) => 16 + 7 * (a[1].length + b[1].length - 2);
    ersetze(namen, [l.filter(breit), l.filter(z => !breit(z))].flatMap(z => abstandHalten(z, abstand, H - m.b)).map(([y, t, x]) =>
      svg('text', { class: 'ende', x, y: y + 4 - 7 * (t.length - 1) }, t.length < 2 ? t[0] : [svg('tspan', null, t[0] + (t[0].endsWith('-') ? '' : ' ')), svg('tspan', { x, dy: 14 }, t[1])])));
  }
  function setze(l) {
    if (l === hell) return false;
    if (hell) { hell.pfad.classList.remove('hervor'); if (hell.rolle === 'viele') hinten.append(hell.pfad); }
    hell = l; oben.replaceChildren();
    if (l) { l.pfad.classList.add('hervor'); if (l.rolle === 'viele') oben.append(hof(l.d), l.pfad); }
    g.classList.toggle('gedimmt', !!(hell || gewaehlt));
    benennen();
    return true;
  }
  function hebe(l) { if (setze(l) && o.beiHervor) o.beiHervor(l ? l.schluessel : null); }
  function zeige(i, cx, cy) {
    akt = i; blase = [cx, cy]; hov.setAttribute('visibility', 'visible');
    const x = X(i), rb = g.getBoundingClientRect(), da = l => l && l.werte[i] != null, fokus = hell || gewaehlt;
    kreuz.setAttribute('x1', x); kreuz.setAttribute('x2', x);
    ersetze(punkte, [[index, 'neutral'], ...alle.filter(l => l === hell || l.rolle !== 'viele').map(l => [l, 's2'])].filter(([l]) => da(l))
      .map(([l, f]) => svg('circle', { class: 'pt-' + f, r: 4, cx: x, cy: Y(l.werte[i]) })));
    STAND.set(box, { tag: o.x[i], hell: hell && hell.schluessel, blase });
    ttZeigen(cx ?? rb.left + x * rb.width / W, cy ?? rb.top + 20, o.tip(i, da(fokus) ? fokus.schluessel : null));
  }
  const hoehen = i => alle.map(l => l.werte[i] == null ? null : Y(l.werte[i]));
  function zeiger(e) {
    const rb = g.getBoundingClientRect(), x = (e.clientX - rb.left) * W / rb.width, y = (e.clientY - rb.top) * H / rb.height;
    const i = Math.max(0, Math.min(n - 1, Math.round((x - m.l) / (W - m.l - m.r) * (n - 1))));
    hebe(alle[naechste(hoehen(i), y, alle.indexOf(hell))] || null);
    zeige(i, e.clientX, e.clientY);
  }
  const waehle = () => { if (hell && o.beiWahl) o.beiWahl(hell === gewaehlt ? null : hell.schluessel); };
  const weg = () => { STAND.delete(box); if (blase) { blase = null; hov.setAttribute('visibility', 'hidden'); ttWeg(); } hebe(null); };
  g.addEventListener('pointermove', zeiger);
  g.addEventListener('pointerleave', weg);
  g.addEventListener('click', e => { zeiger(e); waehle(); });
  box.onkeydown = e => {
    const tag = tagZurTaste(e, akt, n), rauf = e.key === 'ArrowUp';
    if (tag != null) { e.preventDefault(); if (!hell) hebe(nenn || alle[naechste(hoehen(tag), 0)] || null); zeige(tag); }
    else if (rauf || e.key === 'ArrowDown') {                   // zur nächsten Linie an diesem Tag; über der obersten und unter der untersten geht es nicht weiter
      e.preventDefault();
      const h = hoehen(akt), folge = alle.map((l, i) => i).filter(i => h[i] != null).sort((a, b) => h[a] - h[b] || a - b), j = folge.indexOf(alle.indexOf(hell || nenn));
      hebe(alle[folge[j < 0 ? (rauf ? folge.length - 1 : 0) : Math.max(0, Math.min(folge.length - 1, j + (rauf ? -1 : 1)))]] || null);
      zeige(akt);
    }
    else if (e.key === 'Enter' && hell) { e.preventDefault(); waehle(); }
    else if (e.key === 'Escape') { e.stopPropagation(); weg(); }
  };
  box.onblur = weg;

  const alt = STAND.get(box), tag = alt ? o.x.indexOf(alt.tag) : -1;
  g.classList.toggle('gedimmt', !!gewaehlt);
  benennen();
  if (tag >= 0) { setze(alle.find(l => l.schluessel === alt.hell) || null); zeige(tag, ...alt.blase); }
  else if (alt) { STAND.delete(box); ttWeg(); }
  return { hervor: s => { setze(alle.find(l => l.schluessel === s) || null); } };
}

let muster = 0;
// Gestapelte Säulen. o = {kat, stapel:[{name, farbe, werte, muster (schraffiert statt farbig)}], fmt, hoehe, titel, tip(i), oben(i) (Text über der Säule, wo sie breit genug ist)}
export function saeulen(box, o) {
  const W = Math.max(260, box.clientWidth || 600), rand = Math.max(...o.stapel.map(s => s.name.length)) * 7.4 + 14, benannt = rand < W * .23;   // Platz für die Namen neben der letzten Säule
  const H = o.hoehe || 200, m = { l: W < 500 ? 44 : 58, r: benannt ? rand : 8, t: 10, b: 24 }, n = o.kat.length;
  let hi = 0;
  for (let i = 0; i < n; i++) { let s = 0; for (const st of o.stapel) s += Math.max(0, st.werte[i]); hi = Math.max(hi, s); }
  const st = schritt(hi / 3 || 1, true), y1 = Math.ceil(hi / st) * st || st;
  for (let v = 0; v <= y1 + st / 2; v += st) m.l = Math.max(m.l, randLinks([o.fmt(v)]));
  const bw = (W - m.l - m.r) / n, w = o.zahl ? Math.min(52, bw * .84) : Math.min(36, bw * .62);
  const Y = v => m.t + (1 - v / y1) * (H - m.t - m.b);
  const g = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, 'aria-hidden': 'true' });
  for (let v = 0; v <= y1 + st / 2; v += st) g.append(svg('line', { class: v === 0 ? 'achse' : 'gitter', x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }), svg('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end' }, o.fmt(v)));
  const mid = 'muster-' + (++muster), art = s => s.muster ? { class: 'f-muster', fill: `url(#${mid})` } : { class: 'f-' + s.farbe };
  if (o.stapel.some(s => s.muster)) g.append(svg('defs', null, svg('pattern', { id: mid, width: 5, height: 5, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' },
    svg('rect', { class: 'muster-grund', width: 5, height: 5 }), svg('line', { class: 'muster-strich', x1: 0, y1: 0, x2: 0, y2: 5 }))));
  const ziele = []; let akt = n;
  // was die Farben heißen, steht neben der letzten Säule, wie der Name am Ende einer Linie
  if (benannt) {
    let unten = 0;
    const namen = o.stapel.flatMap(s => { const v = Math.max(0, s.werte[n - 1]), y = (Y(unten) + Y(unten + v)) / 2; unten += v; return [[y, s.name]]; });
    abstandHalten(namen, 16, H - m.b);
    for (const [y, t] of namen) g.append(svg('text', { class: 'ende', x: W - m.r + 6 - (bw - w) / 2, y: y + 4 }, t));
  }
  for (let i = 0; i < n; i++) {
    const x = m.l + bw * i + (bw - w) / 2; let basis = 0;
    o.stapel.forEach((s, j) => {
      const v = Math.max(0, s.werte[i]); if (v <= 0) return;
      const yb = Y(basis), y = Y(basis + v);
      const h = Math.max(0, yb - y - (j ? 2 : 0));
      g.append(svg('rect', { ...art(s), x, y, width: w, height: h }));
      basis += v;
    });
    // die Zahl des untersten Teils steht in ihm, oben; ist er dafür zu klein, nennen sie Zeiger und Tabelle
    const text = o.zahl && o.zahl(i), v0 = Math.max(0, o.stapel[0].werte[i]);
    if (text && w >= text.length * 7 && Y(0) - Y(v0) >= 20) g.append(svg('text', { class: 'saeule-zahl', x: x + w / 2, y: Y(v0) + 15, 'text-anchor': 'middle' }, text));
    if (bw > o.kat[i].length * 6 + 2 || i % 2 === 0) g.append(svg('text', { x: x + w / 2, y: H - 6, 'text-anchor': 'middle' }, o.kat[i]));
    const ziel = svg('rect', { class: 'ziel', x: m.l + bw * i, y: m.t, width: bw, height: H - m.t - m.b, fill: 'transparent' });
    ziel.addEventListener('pointermove', e => { akt = i; ttZeigen(e.clientX, e.clientY, o.tip(i)); });
    ziel.addEventListener('pointerleave', ttWeg);
    ziele.push(ziel); g.append(ziel);
  }
  ersetze(box, g);
  // Tastatur wie bei den Linien: Pfeile von Säule zu Säule, Pos1/Ende, Esc
  box.tabIndex = 0; box.setAttribute('role', 'img'); box.setAttribute('aria-label', T.bild.saeulen(o.titel || ''));
  const zeige = i => { akt = i; ziele.forEach((z, j) => z.classList.toggle('an', j === i)); const r = ziele[i].getBoundingClientRect(); ttZeigen(r.left + r.width / 2, r.top + 20, o.tip(i)); };
  const weg = () => { ziele.forEach(z => z.classList.remove('an')); ttWeg(); };
  box.onkeydown = e => {
    const ziel = { ArrowLeft: Math.max(0, akt - 1), ArrowRight: Math.min(n - 1, akt + 1), Home: 0, End: n - 1 }[e.key];
    if (ziel != null) { e.preventDefault(); zeige(ziel); } else if (e.key === 'Escape') { e.stopPropagation(); weg(); }
  };
  box.onblur = weg;
}

// Waagerechte Balken (HTML), wahlweise um eine Nulllinie. zeilen: [{name (Node|Text), wert, inhalt (Node)}]; neutral: grau, für Anteile
// paare: je Zeile ein zweiter, grauer Balken (wert2, inhalt2) auf derselben Nulllinie; ohne wert2 bleibt es bei einem. namen: [Text, Text] nennt die beiden Balken
export function balken(box, zeilen, { divergent = false, neutral = false, paare = false, namen, leerText } = {}) {
  box.classList.toggle('paare', paare); box.classList.toggle('benannt', !!(paare && namen));
  if (!zeilen.length) { ersetze(box, leereAnsicht('klein', { satz: leerText })); return; }
  const um = divergent || paare, werte = zeilen.flatMap(z => paare && z.wert2 != null ? [z.wert, z.wert2] : [z.wert]);
  const maxP = Math.max(0, ...werte), maxN = um ? Math.max(0, ...werte.map(v => -v)) : 0;
  const sp = maxP + maxN || 1, nullX = maxN / sp * 100;
  const einer = (wert, inhalt, farbe, nr) => {
    const breite = Math.abs(wert) / sp * 100, links = wert >= 0 ? nullX : nullX - breite;
    return [paare && namen ? el('span', { class: 'wer' }, namen[nr]) : null, el('span', { class: 'wert' }, inhalt),
      el('span', { class: 'spur' }, um ? el('span', { class: 'null', stil: { left: nullX + '%' } }) : null,
        el('i', { class: farbe, stil: { left: links + '%', width: breite + '%' } }))];
  };
  ersetze(box, zeilen.map(z => {
    const titel = typeof z.name === 'string' ? z.name : z.name.textContent, zwei = paare && z.wert2 != null;
    return [el('span', { class: 'name' + (zwei ? ' doppelt' : ''), title: titel }, z.name), einer(z.wert, z.inhalt, neutral ? 'b-neutral' : z.wert >= 0 ? 'b-s1' : 'b-neg', 0),
      zwei ? einer(z.wert2, z.inhalt2, 'b-neutral', 1) : null];
  }));
}
