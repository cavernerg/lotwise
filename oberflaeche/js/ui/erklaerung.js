// Erklärung am Wort: Das Wort selbst ist gepunktet unterstrichen und erklärt sich in einer gemeinsamen Blase. Maus: schon beim
// Darüberfahren (die Blase bleibt, solange man auf ihr steht), ein Klick hält sie fest. Finger: Tippen öffnet, erneutes Tippen oder
// Tippen daneben schließt. Tastatur: Fokus öffnet, Weitergehen schließt, Enter und Leertaste halten fest. Escape schließt nur sie.
// Der Text steht unsichtbar im DOM; Vorlesehilfen lesen ihn über aria-describedby.
// Dazu das Wörterbuch (T.woerter): Fachwörter im Text zeigen dieselbe Blase; das macht begriffeMarkieren() für die ganze
// Oberfläche an einer Stelle, damit dasselbe Wort überall dieselbe Erklärung hat.
// Alles über el(), also gilt „Beträge verbergen“ auch hier; Erklärtexte selbst nennen keine Beträge.
import { el } from '../dom.js';
import { T } from '../texte.js';

let nr = 0;
const TUT_ETWAS = 'a,button,input,select,textarea,summary';
// Hängt die Erklärung an ein Bedienelement, das selbst schon etwas tut (Sortierknopf, Verweis, Feldname): Darüberfahren und Fokus
// erklären, ein Klick tut weiter, was er immer tat. Gibt das Element zurück. Gleiche Texte liegen nur einmal im DOM.
const ABLAGE = new Map();
export function erklAn(element, text) {
  let id = ABLAGE.get(text);
  if (!id || !document.getElementById(id)) {
    id = 'erkl-' + (++nr);
    if (typeof text === 'string') ABLAGE.set(text, id);
    document.body.append(el('span', { class: 'erkl-text', id }, text));
  }
  return verbinden(element, id);
}
function verbinden(element, id) {
  const neben = (element.getAttribute('aria-describedby') || '').split(' ').filter(x => x && x !== element.dataset.erkl);   // erneut gerufen: ersetzt
  element.classList.add('wort-an');
  element.dataset.erkl = id;
  element.setAttribute('aria-describedby', [...neben, id].join(' '));
  return element;
}
// Nimmt weg, was erklAn an das Element gehängt hat
export function erklLoesen(element) {
  const rest = (element.getAttribute('aria-describedby') || '').split(' ').filter(x => x && x !== element.dataset.erkl);
  if (rest.length) element.setAttribute('aria-describedby', rest.join(' ')); else element.removeAttribute('aria-describedby');
  element.classList.remove('wort-an');
  delete element.dataset.erkl;
}
// Beschriftung mit Erklärung; beschriftung darf ein Element sein. Tut es selbst etwas, bleibt es dabei (wie erklAn).
export function erkl(beschriftung, text) {
  const id = 'erkl-' + (++nr), k = beschriftung instanceof Element ? (beschriftung.matches(TUT_ETWAS) ? beschriftung : beschriftung.querySelector(TUT_ETWAS)) : null;
  if (k) verbinden(k, id);
  return el('span', { class: 'erkl' }, k ? beschriftung : el('span', { class: 'wort', role: 'button', tabindex: '0', 'data-erkl': id, 'aria-describedby': id, 'aria-expanded': 'false' }, beschriftung),
    el('span', { class: 'erkl-text', id }, text));
}

// Gemeinsame Blase und Ereignisse, einmal für das ganze Dokument
const AUF = 120, ZU = 200;   // Millisekunden: nicht bei jedem Vorbeifahren aufgehen; Zeit für den Weg vom Wort auf die Blase
const WORT = '.wort, .begriff', ALLE = WORT + ', .wort-an';
let blase = null, offen = null, ueber = null, fest = false, uhrAuf = 0, uhrZu = 0, mitTab = false, gedrueckt = null, weggedrueckt = null;
const hatZustand = n => n.matches(WORT);
const textVon = n => n.dataset.wort ? [T.woerter[n.dataset.wort].text]
  : [...((n.dataset.erkl ? document.getElementById(n.dataset.erkl) : n.querySelector('.erkl-text')) || { childNodes: [] }).childNodes].map(k => k.cloneNode(true));   // auch eine kleine Tabelle
function ort() {
  const r = offen.getBoundingClientRect(), w = blase.offsetWidth, h = blase.offsetHeight;
  let y = r.bottom + 6;
  if (y + h > innerHeight - 8) y = Math.max(8, r.top - h - 6);
  blase.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + 'px'; blase.style.top = y + 'px';
}
function zeigen(n, bleibt) {
  const inhalt = textVon(n);
  clearTimeout(uhrAuf); clearTimeout(uhrZu);
  if (!inhalt.length) return;
  if (!blase) blase = el('div', { class: 'erkl-blase', id: 'erkl-blase', 'aria-hidden': 'true', hidden: true });
  const wohin = n.closest('dialog') || document.body;   // im offenen Dialog (oberste Ebene) sonst verdeckt
  if (blase.parentNode !== wohin) wohin.append(blase);
  if (offen && offen !== n && hatZustand(offen)) offen.setAttribute('aria-expanded', 'false');
  blase.replaceChildren(...inhalt);
  blase.hidden = false; blase.scrollTop = 0;
  offen = n; fest = !!bleibt;
  if (hatZustand(n)) n.setAttribute('aria-expanded', String(fest));
  ort();
}
export function erklWeg() {
  clearTimeout(uhrAuf); clearTimeout(uhrZu);
  if (blase) blase.hidden = true;
  if (offen && hatZustand(offen)) offen.setAttribute('aria-expanded', 'false');
  offen = null; fest = false;
}
// Baut sich dieselbe Seite neu auf, während jemand liest: danach steht die Blase wieder an demselben Wort. Nach den Aufgaben des
// Beobachters, der die Fachwörter neu markiert
export function erklMerken() {
  if (!offen || !fest && !ueber) return () => {};               // die Maus ist schon weg; den Fokus stellt die Seite selbst wieder her
  const wort = offen.textContent, text = blase.textContent, war = offen, bleibt = fest;
  return () => queueMicrotask(() => {
    const n = war.isConnected ? war : [...document.querySelectorAll(ALLE)].find(x => x.textContent === wort && x.checkVisibility() && textVon(x).map(t => t.textContent ?? t).join('') === text);
    if (n) zeigen(n, bleibt);
  });
}
if (typeof document !== 'undefined') {
  const ausloeser = n => n instanceof Element ? n.closest(ALLE) : null, inBlase = n => !!blase && n instanceof Node && blase.contains(n);
  // Nur eine Maus, die sich bewegt: Schiebt eine neue Seite oder das Rollen ein Wort unter die ruhende, bliebe die Blase ungefragt über dem
  // liegen, wohin man gerade gesprungen ist (pointerover meldet auch das, pointermove nicht).
  document.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse') return;
    const n = inBlase(e.target) ? blase : ausloeser(e.target);
    if (n === ueber) return;
    ueber = n;
    if (!n || fest) return;
    clearTimeout(uhrZu);
    if (n === blase) return;
    clearTimeout(uhrAuf);
    if (n === offen) return;
    if (offen) zeigen(n); else uhrAuf = setTimeout(() => { if (n.isConnected) zeigen(n); }, AUF);
  });
  document.addEventListener('pointerout', e => {
    if (e.pointerType !== 'mouse') return;
    const n = inBlase(e.target) ? blase : ausloeser(e.target);
    if (!n || inBlase(e.relatedTarget) || (e.relatedTarget instanceof Node && n.contains(e.relatedTarget))) return;
    ueber = null;
    clearTimeout(uhrAuf);
    if (offen && !fest) { clearTimeout(uhrZu); uhrZu = setTimeout(erklWeg, ZU); }
  });
  document.addEventListener('pointerdown', e => { mitTab = false; weggedrueckt = null; gedrueckt = e.target instanceof Element && e.target.closest(WORT); }, true);
  document.addEventListener('focusin', e => {
    const n = ausloeser(e.target);
    if (n && !e.relatedTarget && n.textContent === weggedrueckt) return;   // mit Esc geschlossen; der Fokus kommt nur durch das Neuzeichnen zurück
    weggedrueckt = null;
    // Ein Eingabefeld erklärt der Fokus nur, wenn man mit der Tabulatortaste kommt: Die Suche ersetzt ihr Feld und setzt ihn selbst darauf
    if (n && n !== offen && (mitTab || !n.matches('input'))) zeigen(n);
  });
  // Wer in ein Suchfeld tippt, sieht die Treffer darunter
  document.addEventListener('input', e => { if (e.target === offen && e.target.type === 'search') erklWeg(); });
  document.addEventListener('focusout', e => { if (offen && (!fest || mitTab) && ausloeser(e.target) === offen) erklWeg(); });
  document.addEventListener('click', e => {
    if (inBlase(e.target)) return;
    // Eine hohe Blase liegt schon beim Drücken über ihrem Wort: Losgelassen wird dann auf ihr, gemeint ist das Wort
    const r = gedrueckt && e.detail && gedrueckt.getBoundingClientRect(), dort = r && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
    const n = e.target instanceof Element && e.target.closest(WORT) || dort && gedrueckt;
    if (n) {
      e.stopPropagation(); e.preventDefault();   // im Feldnamen: nicht zugleich das Feld bedienen
      if (fest && offen === n) erklWeg(); else zeigen(n, true);
    } else erklWeg();
  }, true);
  document.addEventListener('keydown', e => {
    mitTab = e.key === 'Tab';
    if (e.key === 'Escape' && offen) { e.preventDefault(); e.stopPropagation(); weggedrueckt = ausloeser(document.activeElement) === offen ? offen.textContent : null; erklWeg(); return; }   // ein offener Dialog bleibt
    if ((e.key !== 'Enter' && e.key !== ' ') || !(e.target instanceof Element) || !e.target.matches(WORT)) return;
    e.preventDefault(); e.stopPropagation(); if (fest && offen === e.target) erklWeg(); else zeigen(e.target, true);
  }, true);
  // Beim Rollen (auch durch den Fokus) wandert die Blase mit; ist das Wort weg oder aus dem Bild, schließt sie
  document.addEventListener('scroll', e => {
    if (!offen || inBlase(e.target)) return;
    const r = offen.getBoundingClientRect();
    if (offen.isConnected && r.bottom > 0 && r.top < innerHeight) ort(); else erklWeg();
  }, true);
}

// Wörterbuch: Schreibweise → Schlüssel, längste zuerst („Kaufpreise“ vor „Kaufpreis“); in einem Dateinamen wird nichts markiert
const FORMEN = new Map(Object.entries(T.woerter).flatMap(([k, w]) => w.formen.map(f => [f, k])));
const SUCHE = new RegExp('(?<![\\p{L}\\p{N}-])(' + [...FORMEN.keys()].sort((a, b) => b.length - a.length).map(f => f.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')).join('|') + ')(?![\\p{L}\\p{N}])(?![^,:]*\\.(?:pdf|csv|zip)(?![\\p{L}\\p{N}]))', 'gu');
const NIE = 'a,button,summary,select,textarea,code,svg,script,style,h1,.erkl,.erkl-text,.erkl-blase,.begriff,.wort,.wort-an,.toast,.ttip,[role=button],[contenteditable]';
const ABSCHNITT = 'section,table,ul,fieldset,.hinweis,.formular,dialog,#seite';
function textMarkieren(n) {
  const e = n.parentElement;
  SUCHE.lastIndex = 0;
  if (!e || !SUCHE.test(n.data) || e.closest(NIE)) return;
  const feld = e.closest('label');
  if (feld && feld.querySelector('input[type=checkbox],input[type=radio]')) return;   // der ganze Text schaltet dort um
  const ort = e.closest(ABSCHNITT), da = new Set([...(ort ? ort.querySelectorAll('.begriff') : [])].filter(b => { const d = b.closest('details:not([open])'); return !d || d.contains(e) || b.closest('summary'); }).map(b => b.dataset.wort));   // was zugeklappt steht, zählt nicht
  const teile = []; let ab = 0;
  SUCHE.lastIndex = 0;
  for (const m of n.data.matchAll(SUCHE)) {
    const k = FORMEN.get(m[1]);
    if (da.has(k)) continue;   // je Abschnitt einmal genügt
    da.add(k);
    teile.push(n.data.slice(ab, m.index), el('span', { class: 'begriff', role: 'button', tabindex: '0', 'data-wort': k, 'aria-describedby': 'erkl-wort-' + k, 'aria-expanded': 'false' }, m[1]));
    ab = m.index + m[1].length;
  }
  if (!teile.length) return;
  for (const t of teile) if (t instanceof Element && !document.getElementById('erkl-wort-' + t.dataset.wort)) document.body.append(el('span', { class: 'erkl-text', id: 'erkl-wort-' + t.dataset.wort }, T.woerter[t.dataset.wort].text));
  teile.push(n.data.slice(ab));
  // in einer Zeile aus Kästchen (flex, grid) wäre jedes Textstück ein eigenes: dort bleibt der Text in einem
  if (/flex|grid/.test(getComputedStyle(e).display)) n.replaceWith(el('span', null, teile)); else n.replaceWith(...teile.filter(t => t !== ''));
}
export function begriffeMarkieren(wurzel) {
  if (wurzel.nodeType === 3) { textMarkieren(wurzel); return; }
  if (!(wurzel instanceof Element) || wurzel.closest('.begriff')) return;
  const w = document.createTreeWalker(wurzel, NodeFilter.SHOW_TEXT), l = [];
  while (w.nextNode()) l.push(w.currentNode);
  l.forEach(textMarkieren);
}
// alles, was in Seite und Fenstern neu dazukommt, noch vor dem nächsten Bild
export function begriffeBeobachten() {
  const b = new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.isConnected) begriffeMarkieren(n); });
  for (const w of document.querySelectorAll('#seite, #baender, dialog')) b.observe(w, { childList: true, subtree: true });
}
