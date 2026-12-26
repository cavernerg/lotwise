// Fenster „Hinzufügen“ (#formular): Belege bringen alle Zahlen mit, darum stehen sie zuerst; ohne Beleg geht es von Hand.
// Aufruf von überall: mit('hinzufuegen', m => m.oeffnen()). Dazu das Hochladen selbst: Lauf in Paketen und Ergebnis je Datei (#lauf auf
// der Seite der Belege).
import { fehlerAmKnopf } from '../ui/felder.js';
import { $, el, ersetze } from '../dom.js';
import { api } from '../api.js';
import { D, STATUS, buchungAusDepot, depotBereit, depotListe, liste, papier } from '../daten.js';
import { datum, stk, zeitpunkt } from '../format.js';
import { lade, mit } from '../laden.js';
import { auswaehlen, lesenEintraege } from '../ordner.js';
import { T } from '../texte.js';
import { adresse, gehe, seitenLink } from '../zustand.js';
import { ablage, waehlen, zuDenBelegen, ziehen } from '../ui/ablage.js';
import { haken, knopf, marke, mehrKnopf } from '../ui/bausteine.js';
import { belegWeg, selbstAdresse } from '../ui/beleg.js';
import { schmal } from '../ui/breite.js';
import { oeffnen as fenster } from '../ui/maske.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { kaufLink, offenePruef } from '../ui/rahmen.js';
import { stillAktualisieren } from './aktionen.js';

// ---------- Gezogenes ----------
const laden = (dateien, extra) => mit('belege', m => m.hochladen(dateien, extra));
// Einträge aus ui/ablage.js; Ordner rekursiv, Dateien und Ordner gemischt
export async function gezogenes(eintraege, dateien) {
  if (!eintraege.some(e => e.isDirectory)) { laden(dateien); return; }
  const zeige = n => { const l = $('lauf'); if (l && !uploadLaeuft()) { l.hidden = false; ersetze(l, el('div', { class: 'lauf er-lauf', role: 'status' }, el('h2', null, T.hinz.lauf.ordner(n)))); } };
  zeige(0);
  const r = await lesenEintraege(eintraege, n => { if (n % 50 === 0) zeige(n); });
  laden(r.dateien, { unlesbar: r.unlesbar });
}

// ---------- Hochladen ----------
// In Pakete geteilt (Server: höchstens 100 Dateien und 50 MiB je Anfrage, zwei Uploads je Konto zugleich), nacheinander gesendet; 429
// und Abbrüche werden mit Pause wiederholt; anhalten und fortsetzen; die App bleibt bedienbar.
const PAKET_DATEIEN = 25, PAKET_BYTES = 20 * 2 ** 20, PAUSEN = [2, 5, 10, 20, 30, 30, 30, 30], EXPORT_DATEI = /\.(csv|json|zip)$/i;
const schlaf = s => new Promise(r => setTimeout(r, s * 1000));
let LAUF = null;
export const uploadLaeuft = () => !!(LAUF && (LAUF.laeuft || LAUF.rest.length));
function pakete(posten) {
  const aus = []; let akt = [], groesse = 0;
  for (const p of posten) {
    if (akt.length && (akt.length >= PAKET_DATEIEN || groesse + p.f.size > PAKET_BYTES)) { aus.push(akt); akt = []; groesse = 0; }
    akt.push(p); groesse += p.f.size;
  }
  if (akt.length) aus.push(akt);
  return aus;
}
const warnen = e => { e.preventDefault(); e.returnValue = ''; };
// dateien: File oder {f, ordner}; extra: {andere, unlesbar} aus dem Einlesen von Ordnern. Nur PDFs gehen an den Server.
export async function hochladen(dateien, extra = {}) {
  if (LAUF && LAUF.laeuft) { toast(T.hinz.lauf.laeuftSchon); return; }
  const posten = dateien.map(d => d instanceof Blob ? { f: d, ordner: '' } : d), { pdfs, andere } = auswaehlen(posten), uebergangen = andere + (extra.andere || 0);
  // Export-Dateien (CSV, JSON, ZIP) nicht stumm übergehen, sondern mit Vorschau dorthin leiten, wo sie eingelesen werden
  const exporte = posten.map(p => p.f).filter(f => EXPORT_DATEI.test(f.name)), unlesbar = [...(extra.unlesbar || [])];
  if (!pdfs.length) {
    const l = $('lauf'); if (l) l.replaceWith(laufEl());   // „Ordner wird gelesen“ wieder weg
    if (exporte.length) toast(T.hinz.lauf.export(exporte.length), () => mit('einstellungen', m => m.importAusBelege(exporte[0])), T.hinz.lauf.zurVorschau);
    else if (dateien.length || unlesbar.length) toast(T.hinz.lauf.keinPdf(uebergangen));
    return;
  }
  LAUF = { gesamt: pdfs.length, bytes: pdfs.reduce((s, p) => s + p.f.size, 0), fertig: 0, dateien: [], summen: {}, von_selbst: {}, rest: pakete(pdfs), laeuft: true, angehalten: false, warte: 0, fehler: null,
    selbstVor: STATUS && STATUS.pruefliste ? STATUS.pruefliste.von_selbst || {} : null, andere: uebergangen, ausOrdner: posten.some(p => p.ordner), importe: exporte.length, unlesbar };
  AUF.clear();
  if (!$('lauf')) gehe({}, true);   // die Seite der Belege hat einen Platz dafür; dort wird nichts neu aufgebaut
  await weiterLaden();
}
async function weiterLaden() {
  const L = LAUF;
  L.laeuft = true; L.angehalten = false; L.fehler = null;
  document.body.dataset.upload = 'laeuft';
  addEventListener('beforeunload', warnen);
  laufZeigen();
  try {
    while (L.rest.length && !L.angehalten) {
      // jede Datei vorher lesen: eine nicht lesbare (z. B. Platzhalter einer Cloud-Ablage, nicht heruntergeladen) wird übersprungen
      // und am Ende mit Unterordner genannt, statt das ganze Paket scheitern zu lassen
      const paket = L.rest[0], form = new FormData(), gesendet = [], kaputt = [];
      for (const p of paket) {
        try { form.append('dateien', new Blob([await p.f.arrayBuffer()], { type: 'application/pdf' }), p.f.name); gesendet.push(p); }
        catch (e) { kaputt.push({ name: p.f.name, ordner: p.ordner }); }
      }
      let r = gesendet.length ? null : { dateien: [], summen: {} };
      for (let versuch = 0; !r; versuch++) {
        try { r = await api('/api/dokumente', { form }); }
        catch (e) {
          // 408 wie ein Abbruch, 429/503 mit Pause (Retry-After, wenn angegeben); 507 Speicher voll: anhalten und sagen, was zu tun ist
          const nochmal = [0, 408, 429, 502, 503, 504, 524].includes(e.status);   // dieselbe Datei noch einmal ist gefahrlos (schon vorhanden)
          if (!nochmal || versuch >= PAUSEN.length) { L.fehler = e.status === 507 ? T.hinz.lauf.voll(L.fertig, L.gesamt) : T.hinz.lauf.fehler(fehlerText(e), L.fertig, L.gesamt); L.angehalten = true; break; }
          L.warte = Math.min(120, e.warten > 0 ? e.warten : PAUSEN[versuch]); L.beschaeftigt = [429, 503].includes(e.status); laufZeigen();
          await schlaf(L.warte);
          L.warte = 0;
          if (L.angehalten) break;
          laufZeigen();
        }
      }
      if (!r) break;
      L.rest.shift();
      L.fertig += paket.length;
      L.unlesbar.push(...kaputt);
      r.dateien.forEach((d, i) => { if (gesendet[i]) d.ordner = gesendet[i].ordner; });   // Unterordner nur im Browser, für die Anzeige
      L.dateien.push(...r.dateien);
      for (const [k, n] of Object.entries(r.summen || {})) L.summen[k] = (L.summen[k] || 0) + n;
      for (const [k, n] of Object.entries(r.von_selbst || {})) L.von_selbst[k] = (L.von_selbst[k] || 0) + n;
      laufZeigen();
    }
  } finally {
    L.laeuft = false;
    removeEventListener('beforeunload', warnen);
  }
  const fertig = !L.rest.length;
  if (fertig) L.auszuege = await auszuegeVon(L.dateien);
  // Ergebnis zeigen; neu aufgebaut wird nur, wenn dabei keine Eingabe verloren geht (sonst nur der Kasten des Uploads)
  laufZeigen();
  if (fertig && !$('lauf')) toast(T.hinz.erg.fertig(L.gesamt));   // steht das Ergebnis schon auf der Seite, keine Meldung darüber
  try {
    await stillAktualisieren();
    await depotBereit();                                 // auf dieser Seite kommt das Depot nach: erst mit ihm sind Papier und Stückzahl bekannt
    if (fertig) { L.titel = await fragenTitel(L.dateien); L.aktuell = true; if (LAUF === L) laufZeigen(); }   // jetzt sind Papier, Stückzahl und Frage bekannt
  } finally { delete document.body.dataset.upload; }   // erst danach ist der Upload ganz fertig
}
// Depotauszüge unter den hochgeladenen Dateien (auch schon vorhandene): was der Vergleich mit der Bank ergab, neueste zuerst
async function auszuegeVon(dateien) {
  const ids = new Set(dateien.filter(d => ['ohne_buchungsinhalt', 'schon_vorhanden', 'bestaetigt', 'weitere_fassung'].includes(d.ergebnis)).flatMap(d => [d.dokument_id, d.fassung_von]).filter(Boolean));
  if (!ids.size) return [];
  try {
    const { stichtage } = await api('/api/abgleich'), l = stichtage.filter(x => ids.has(x.dokument_id)).sort((a, b) => b.stichtag.localeCompare(a.stichtag));
    const depots = l.length && new Set(stichtage.map(x => x.depot)).size > 1 ? await depotListe() : [];   // der Name steht nur bei mehreren Depots da
    // Fragen, die der Vergleich gestellt hat (ohne die, die sich von selbst lösen)
    const offen = l.some(x => x.abweichung) ? new Set((await api('/api/pruefliste')).pruefpunkte.filter(p => !p.von_selbst).map(p => p.id)) : null;
    const fragen = x => api(`/api/abgleich?stichtag=${x.stichtag}&depot=${encodeURIComponent(x.depot)}`).then(r => r.positionen.map(p => p.pruefpunkt_id).filter(id => offen.has(id)));
    return await Promise.all(l.map(async x => ({ ...x, name: (depots.find(d => d.id === x.depot) || {}).name || '', fragen: x.abweichung ? await fragen(x) : [] })));
  } catch (e) { return []; }   // nur eine Zugabe: das Ergebnis des Hochladens steht trotzdem da
}
// Titel der Fragen, wie sie auf der Seite der Belege stehen; kennt sie niemand, bleibt der Satz aus der Antwort
async function fragenTitel(dateien) {
  const ids = new Set(dateien.flatMap(d => (d.pruefpunkte || []).map(p => p.id))), aus = new Map();
  if (!ids.size) return aus;
  try {
    const [{ pruefpunkte }, m] = await Promise.all([liste('/api/pruefliste'), lade('fragen')]);
    for (const p of pruefpunkte) if (ids.has(p.id)) aus.set(p.id, m.frage(p).titel);
  } catch (e) { /* nur eine Zugabe */ }
  return aus;
}

// ---------- Lauf und Ergebnis ----------
// Ansage für Vorleseprogramme: ein bleibendes Element, höchstens alle zehn Prozent ein neuer Satz
let ansage = null;
function ansagen(L) {
  const stufe = L.fehler || (L.laeuft || L.rest.length ? `${Math.floor(L.fertig / L.gesamt * 10)}|${L.angehalten}|${L.warte > 0}` : 'fertig');
  ansage ||= el('p', { class: 'vh', role: 'status' });
  if (L.gesagt === stufe) return;
  L.gesagt = stufe;
  const text = L.fehler ? L.fehler : L.laeuft || L.rest.length ? T.hinz.lauf.gelesen(L.fertig, L.gesamt) + '. ' + laufSatz(L) : titelVon(L);
  setTimeout(() => { ansage.textContent = text; }, 50);        // nach dem Einhängen, sonst wird nichts vorgelesen
}
const laufSatz = L => L.warte ? (L.beschaeftigt ? T.hinz.lauf.beschaeftigt(L.warte, L.gesamt - L.fertig) : T.hinz.lauf.weg(L.gesamt - L.fertig))
  : L.angehalten ? (L.laeuft ? T.hinz.lauf.haelt : T.hinz.lauf.angehalten(L.gesamt - L.fertig)) : T.hinz.lauf.offenLassen;
export function laufZeigen() {
  const n = $('lauf');
  if (n) {
    const war = document.activeElement, wo = n.contains(war) ? war.dataset.fokus : null, neu = laufEl();
    n.replaceWith(neu);
    const ziel = wo && neu.querySelector(`[data-fokus="${wo}"]`); if (ziel) ziel.focus({ preventScroll: true });
  }
  const w = $('schrittWarten'); if (w) w.hidden = !uploadLaeuft();   // „erst fertig hochladen“ nur, solange der Upload läuft
}
export function laufEl() {
  if (!LAUF) return el('div', { id: 'lauf', hidden: true });
  const L = LAUF;
  ansagen(L);
  if (!(L.laeuft || L.rest.length)) return el('div', { id: 'lauf' }, ansage, uploadErgebnis(L, () => { LAUF = null; laufZeigen(); }));
  // während des Laufs nur Fortschritt und Summen; einzeln steht da, worum man sich selbst kümmern muss
  const prozent = Math.floor(L.fertig / L.gesamt * 100);
  return el('section', { class: 'lauf er-lauf', id: 'lauf', 'aria-labelledby': 'h-lauf' }, ansage,
    el('div', { class: 'er-kopf' }, el('h2', { id: 'h-lauf' }, T.hinz.lauf.gelesen(L.fertig, L.gesamt)),
      L.laeuft && !L.angehalten ? knopf(T.hinz.lauf.anhalten, { 'data-fokus': 'halt', onclick: () => { L.angehalten = true; laufZeigen(); } })
        : knopf(T.hinz.lauf.fortsetzen, { 'data-fokus': 'halt', 'data-schreibt': '', onclick: () => { if (L.laeuft) { L.angehalten = false; laufZeigen(); } else weiterLaden(); } }, 'haupt')),
    el('div', { class: 'er-balken', role: 'progressbar', 'aria-label': T.hinz.lauf.balkenAria, 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(prozent) }, el('i', { stil: { width: prozent + '%' } })),
    L.fehler ? el('p', { class: 'fehlertext' }, L.fehler) : el('p', null, laufSatz(L)),
    L.gesamt >= 100 ? el('p', { class: 'hilfe' }, T.hinz.lauf.umfang(L.gesamt, L.bytes)) : null,
    L.dateien.length || L.unlesbar.length ? summenEl(L) : null, fehlerListe(L));
}

// Ergebnis je Datei (Hochladen, ZIP der Belege): wenige als Bänder, ab zehn nach Ergebnis und Grund zusammengefasst, zuerst, worum
// man sich kümmern muss. Die Summen ergeben zusammen die Zahl der Dateien, dazu kommen die Fragen aus dem Vergleich mit der Bank.
const WENIGE = 10;
const REIHE = ['pruefliste', 'abgewiesen', 'verknuepft', 'neu_gebucht', 'bestaetigt', 'weitere_fassung', 'ohne_buchungsinhalt', 'schon_vorhanden'];
const ZEICHEN = { neu_gebucht: 'ok', verknuepft: 'ok', bestaetigt: 'ok', pruefliste: 'ca', abgewiesen: 'er-nicht' };
// alle Dateien mit denen, die schon der Browser nicht öffnen konnte. Ein Depotauszug ist verglichen, auch wenn er Eingetragenes bestätigt
const alleVon = x => [...(x.dateien || []).map(d => d.ergebnis === 'bestaetigt' && istAuszug(x, d) ? { ...d, ergebnis: 'ohne_buchungsinhalt' } : d), ...(x.unlesbar || []).map(u => ({ datei: u.name, ordner: u.ordner, ergebnis: 'abgewiesen', unlesbar: true }))];
const zahlen = x => { const l = alleVon(x), z = k => l.filter(d => d.ergebnis === k).length; return { z, alle: l.length, eingetragen: z('neu_gebucht') + z('verknuepft'), nicht: z('abgewiesen') }; };
const titelVon = x => { const n = zahlen(x); return T.hinz.erg.titel(n.eingetragen, n.alle, n.z('pruefliste'), n.nicht); };
// Fragen aus dem Vergleich der Depotauszüge, jede einmal und ohne die, die schon bei einer Datei stehen
const ausVergleich = x => { const da = new Set((x.dateien || []).flatMap(d => (d.pruefpunkte || []).map(p => p.id))); return [...new Set((x.auszuege || []).flatMap(a => a.fragen || []))].filter(id => !da.has(id)); };
// Was Lotwise dabei von selbst getan hat, je Art; vieles kommt erst nach der letzten Datei dazu, darum zählt der Stand
function vonSelbst(x) {
  const jetzt = x.selbstVor && STATUS && STATUS.pruefliste && STATUS.pruefliste.von_selbst, W = T.hinz.erg.selbstArt;
  const n = k => jetzt ? Math.max(0, (jetzt[k] || 0) - (x.selbstVor[k] || 0), x.aktuell ? 0 : x.von_selbst[k] || 0) : (x.von_selbst || {})[k] || 0;
  return Object.keys(W).filter(n).map(k => `${n(k).toLocaleString('de-DE')} ${W[k][n(k) === 1 ? 0 : 1]}`);
}
export function uploadErgebnis(x, ausblenden) {
  const alle = alleVon(x), n = zahlen(x), verglichen = ausVergleich(x), fragen = n.z('pruefliste') + verglichen.length, auszuege = x.auszuege || [], selbst = vonSelbst(x), viele = alle.length >= WENIGE;
  const erste = [...(x.dateien || []).flatMap(d => d.pruefpunkte || []).map(p => p.id), ...verglichen][0], beantwortet = x.aktuell && STATUS && STATUS.pruefliste && !offenePruef();
  return el('section', { class: 'lauf er-lauf', 'aria-labelledby': 'h-lauf' },
    el('div', { class: 'er-kopf' }, el('h2', { id: 'h-lauf' }, titelVon(x)), el('div', { class: 'knopfreihe' }, knopf(T.hinz.erg.ausblenden, { onclick: ausblenden, 'data-fokus': 'weg' }, 'leise'),
      // am Rechner steht darunter schon die Frage mit ihrem Hauptknopf; am Handy ist sie außer Sicht
      fragen && !beantwortet ? el('a', { class: schmal() ? 'knopf haupt' : 'knopf', 'data-fokus': 'frage', href: adresse('belege', '', { t: 'pruefen', p: erste ? String(erste) : '' }), onclick: zurFrage }, T.hinz.erg.fragen(fragen)) : null)),
    summenEl(x),
    selbst.length ? el('p', { id: 'vonSelbst' }, T.hinz.erg.selbst(selbst), ' ', el('a', { href: selbstAdresse() }, T.hinz.erg.selbstAnsehen)) : null,
    STATUS && STATUS.belege && STATUS.belege.wartend ? el('p', null, T.hinz.lauf.liestWeiter) : null,
    auszuege.length ? el('div', { class: 'auszuege' }, auszuege.slice(0, 3).map(auszugEl), auszuege.length > 3 ? aufklappEl('auszuege', T.hinz.erg.weitere(auszuege.length - 3), () => el('div', null, auszuege.slice(3).map(auszugEl))) : null) : null,
    viele ? null : el('ul', { class: 'ergebnisse er-liste' }, [...alle].sort((a, b) => REIHE.indexOf(a.ergebnis) - REIHE.indexOf(b.ergebnis)).map(d => { const z = zeileEl(d, x); if (d.ergebnis === 'abgewiesen') z.classList.add('selbst'); return z; })),
    einzelheitenEl(alle, x, viele),
    x.andere ? el('p', { class: 'hilfe' }, T.hinz.erg.andere(x.andere, x.ausOrdner), x.importe ? [' ', T.hinz.erg.exporte(x.importe), ' ', el('a', { href: seitenLink('einstellungen', 'h-import') }, T.hinz.erg.zumImport)] : null) : null);
}
// Die Frage steht unter dem Ergebnis: dorthin rollen, wenn sie schon da ist (sonst wechselt die Adresse und die Seite zeigt sie)
function zurFrage(e) {
  const f = $('pfall');
  if (!f || !f.childElementCount || new URL(e.currentTarget.href).hash !== location.hash) return;
  e.preventDefault(); f.scrollIntoView({ block: 'start' }); const k = f.querySelector('h2, h3'); if (k) { k.tabIndex = -1; k.focus({ preventScroll: true }); }
}
const auszugEl = x => el('p', { class: 'auszug-verglichen' }, haken(x.abweichung ? 'of' : 'ok', x.abweichung ? T.abgl.status.abweichung : T.abgl.stimmt), el('span', null,
  T.belege.verglichen(datum(x.stichtag), x.name, x.positionen - x.abweichung, x.positionen), ' ', el('a', { href: adresse('abgleich', '', { b: x.stichtag + '~' + x.depot, p: '', t: 'pruefen' }) }, T.belege.verglichenAnsehen(x.abweichung))));
const istAuszug = (x, d) => (x.auszuege || []).some(a => a.dokument_id === d.dokument_id || a.dokument_id === d.fassung_von);
// „12 eingetragen, 1 mit deinem Eintrag verknüpft, 1 Frage, 1 nicht gelesen“
function summenEl(x) {
  const { z, nicht } = zahlen(x), verglichen = alleVon(x).filter(d => d.ergebnis === 'ohne_buchungsinhalt' && istAuszug(x, d)).length, S = T.hinz.erg.summe;
  const teile = [[z('neu_gebucht'), S.eingetragen], [z('verknuepft'), S.verknuepft], [z('pruefliste') + ausVergleich(x).length, S.fragen], [nicht, S.nicht], [verglichen, S.verglichen], [z('ohne_buchungsinhalt') - verglichen, S.ohne],
    [z('bestaetigt') + z('schon_vorhanden') + z('weitere_fassung'), S.vorhanden]].filter(([n]) => n > 0);
  return el('p', { class: 'lauf-summen' }, teile.map(([n, t]) => n.toLocaleString('de-DE') + ' ' + t(n)).join(', '));
}
// worum man sich selbst kümmern muss, schon während des Laufs; höchstens fünf sichtbar
function fehlerListe(x) {
  const l = alleVon(x).filter(d => d.ergebnis === 'abgewiesen');
  return l.length ? el('div', { class: 'selbst' }, el('ul', { class: 'ergebnisse er-liste' }, l.slice(0, 5).map(d => zeileEl(d, x, false))),
    l.length > 5 ? aufklappEl('selbst', T.hinz.erg.weitere(l.length - 5), () => el('ul', { class: 'ergebnisse er-liste' }, l.slice(5).map(d => zeileEl(d, x, false)))) : null) : null;
}
// eine Datei: Name (das Ende bleibt sichtbar, voller Pfad als title), was daraus wurde, rechts der Weg
// imGrund: Die Überschrift der Gruppe nennt den Grund schon
function zeileEl(d, x, mitWeg = true, imGrund = false) {
  const pfad = (d.ordner ? d.ordner + '/' : '') + d.datei, nicht = d.ergebnis === 'abgewiesen' && !imGrund, text = imGrund ? null : el('span', { class: 'er-text' }, wasWurde(d, x));
  if (d.ergebnis === 'schon_vorhanden' && d.dokument_id && mitWeg && text)
    liste(`/api/dokumente/${d.dokument_id}`).then(r => { text.textContent = T.hinz.erg.schon(datum(r.dokument.eingang.slice(0, 10))) + ohneWirkung(d); }).catch(() => {});
  return el('li', null, el('div', { class: 'er-datei' }, el('span', { class: 'er-name' }, nicht ? [marke('er-nicht', T.hinz.erg.name.abgewiesen), ' '] : null,
    el('span', { class: 'datei ende', title: pfad }, el('bdi', null, pfad))), text), mitWeg ? wegEl(d) : null);
}
function vorgang(d) {
  const id = d.buchungen && d.buchungen[0], b = id ? buchungAusDepot(id) : null;
  if (!b) return '';
  const t = D.tranchen.find(x => x.buchung_id === id), ab = t ? null : D.tranchen.flatMap(x => x.abgaenge).filter(a => a.buchung_id === id), stueck = t ? t.stueck : ab.length ? ab.reduce((s, a) => s + a.stueck, 0) : 0;
  return T.hinz.erg.vorgang(T.art[b.art] || T.herkunft[b.art] || b.art, stueck ? stk(stueck) : '', papier(b.isin).name || b.isin) + (d.buchungen.length > 1 ? T.hinz.erg.mehr(d.buchungen.length - 1) : '');
}
// Schon da oder nur dazugelegt, aber eine Buchung daraus zählt nicht mit
const ohneWirkung = d => (d.ausser_kraft || []).length ? T.hinz.erg.ausserKraft(d.ausser_kraft.length) : '';
function wasWurde(d, x) {
  const E = T.hinz.erg, wartet = d.offen ? E.wartet(d.offen) : '';
  switch (d.ergebnis) {
    case 'neu_gebucht': return (vorgang(d) || E.eingetragen) + wartet;
    case 'verknuepft': return E.verknuepft(vorgang(d)) + ((d.aenderungen || []).length ? E.geaendert(d.aenderungen.length) : '');
    case 'bestaetigt': return E.bestaetigt(vorgang(d));
    case 'schon_vorhanden': return E.schon('') + ohneWirkung(d);
    case 'weitere_fassung': return E.fassung + ohneWirkung(d);
    case 'pruefliste': return fragenText(d, x) + wartet;
    case 'ohne_buchungsinhalt': return istAuszug(x, d) ? E.verglichen : E.ohne(T.belege.belegart[d.belegart] || '');
    default: return d.unlesbar ? E.nichtLesbar : E.grund[d.grund] || E.abgewiesen(d.grund);
  }
}
const fragenText = (d, x) => [...new Set((d.pruefpunkte || []).map(p => x.titel && x.titel.get(p.id) || p.text))].join(' ') || T.hinz.erg.frage;
function wegEl(d) {
  const E = T.hinz.erg, id = d.buchungen && d.buchungen[0], b = id ? buchungAusDepot(id) : null, frage = (d.pruefpunkte || [])[0];
  if (d.ergebnis === 'abgewiesen') return knopf(E.neueDatei, { 'data-schreibt': '', onclick: () => waehlen() }, 'leise');
  if (d.ergebnis === 'pruefliste') return frage ? el('a', { href: adresse('belege', '', { t: 'pruefen', p: String(frage.id) }), onclick: zurFrage }, E.fragen(1)) : null;
  if (b) { const t = D.tranchen.find(x => x.buchung_id === id); return t ? el('a', { href: kaufLink(t.id, b.isin) }, E.kaufAnsehen) : el('a', { href: seitenLink('papier', b.isin) }, E.papierAnsehen); }
  return d.dokument_id ? belegWeg(d.dokument_id, { von: d.datei || '' }) : null;
}
// Aufklappen übersteht das laufende Aktualisieren (Zustand je Schlüssel); der Inhalt wird erst beim Öffnen gebaut
const AUF = new Map();
function aufklappEl(schluessel, kopf, inhalt, { offen = false, klasse = '' } = {}) {
  const d = el('details', { class: ('auf gruppe ' + klasse).trim(), open: (AUF.has(schluessel) ? AUF.get(schluessel) : offen) ? true : null },
    el('summary', { onclick: () => AUF.set(schluessel, !d.open) }, kopf));      // „toggle“ kommt später: dazwischen kann die Seite neu zeichnen
  const fuellen = () => { if (d.open && d.childElementCount < 2) d.append(inhalt()); };
  d.addEventListener('toggle', () => { AUF.set(schluessel, d.open); fuellen(); });
  fuellen();
  return d;
}
// Einzelheiten: je Ergebnis und Grund eine Zeile mit Anzahl; Fragen und nicht Gelesenes offen, erst zehn, dann alle
function einzelheitenEl(alle, x, viele) {
  if (!alle.length) return null;
  const gruppen = new Map(), grund = d => d.ergebnis === 'pruefliste' ? fragenText(d, x) : d.ergebnis === 'abgewiesen' || ohneWirkung(d) || istAuszug(x, d) && d.ergebnis === 'ohne_buchungsinhalt' ? wasWurde(d, x) : '';
  for (const d of alle) { const k = d.ergebnis + '|' + grund(d); if (!gruppen.has(k)) gruppen.set(k, []); gruppen.get(k).push(d); }
  const sortiert = [...gruppen].sort((a, b) => REIHE.indexOf(a[1][0].ergebnis) - REIHE.indexOf(b[1][0].ergebnis) || b[1].length - a[1].length);
  return aufklappEl('einzelheiten', T.hinz.erg.einzelheiten, () => el('div', { class: 'gruppen' }, sortiert.map(([k, ds]) => {
    const art = ds[0].ergebnis, g = grund(ds[0]), zeile = d => zeileEl(d, x, true, !!g);
    return aufklappEl('g:' + k, [marke(ZEICHEN[art] || 'ne', T.hinz.erg.name[art] || art), el('span', null, el('b', null, T.hinz.erg.gruppe(ds.length)), g ? ': ' + g : null)], () => {
      const ul = el('ul', { class: 'ergebnisse er-liste' }), fuss = el('div');
      const zeige = alles => {
        ersetze(ul, (alles ? ds : ds.slice(0, WENIGE)).map(zeile));
        ersetze(fuss, ds.length > WENIGE ? mehrKnopf(alles, T.zeigen.alle(ds.length), () => { zeige(true); ul.children[WENIGE].querySelector('a, button')?.focus(); }, () => { zeige(false); fuss.firstChild.focus(); }) : null);
      };
      zeige(false);
      return el('div', null, ul, fuss);
    }, { offen: viele && ['pruefliste', 'abgewiesen'].includes(art), klasse: viele && art === 'abgewiesen' ? 'selbst' : '' });
  })), { offen: viele });
}

// ---------- Das Fenster ----------
const ART = [['kauf', T.hinz.kauf], ['verkauf', T.hinz.verkauf], ['ertrag', T.hinz.ertrag]], KONTO = ['einzahlung', 'auszahlung'];
// vor: schon Eingetragenes, wenn man aus einem Formular zurückkommt; es geht in die nächste Art mit
export function oeffnen({ vor = {} } = {}) {
  const dlg = $('formular'), zu = () => { dlg.close('ok'); zuDenBelegen(); };
  const flaeche = ablage({ id: 'ablageFenster', dann: dateien => { zu(); laden(dateien); } });
  const lauf = STATUS && STATUS.eingangsordner && STATUS.eingangsordner.letzter_lauf, getippt = Object.keys(vor).length;
  zeige(T.hinz.titel, knopf(T.akt.schliessen, { onclick: () => dlg.close('ab') }, 'leise'), [
    el('section', { 'aria-labelledby': 'h-hinz-b' }, el('h3', { id: 'h-hinz-b' }, T.hinz.belege), el('p', null, T.hinz.belegeText), flaeche, lauf ? el('p', { class: 'hilfe' }, T.hinz.eingang(zeitpunkt(lauf))) : null),
    el('section', { 'aria-labelledby': 'h-hinz-v' }, el('h3', { id: 'h-hinz-v' }, T.hinz.vonHand), getippt ? el('p', { class: 'hilfe' }, T.hinz.bleibt) : null,
      el('div', { class: 'hz-arten' }, ART.map(([richtung, text]) => knopf(text, { 'data-schreibt': '', onclick: () => mit('eingabe', m => m.eingabeDialog({ richtung, vor })) })),
        KONTO.map(art => knopf(T.umsaetze.art[art], { 'data-schreibt': '', onclick: () => mit('kontobuchung', m => m.kontobuchungDialog({ art, vor })) })),
        knopf(T.hinz.anderes, { 'data-schreibt': '', onclick: () => anderes(vor) }))),
    el('p', null, el('a', { href: seitenLink('einstellungen', 'h-import'), onclick: () => dlg.close('ok') }, T.hinz.csv))], vor);
  ziehen(dlg.firstChild, flaeche, zu);                     // auf die Fläche oder irgendwo ins Fenster
  (getippt ? dlg.querySelector('.hz-arten button') : flaeche.querySelector('button')).focus();
}
// „Etwas anderes“: alle Arten ohne eigenes Formular in ihren Gruppen
async function anderes(vor) {
  await mit('eingabe', async m => {
    let R;
    try { R = await m.regeln(); } catch (e) { fehlerAmKnopf(e); return; }
    const gruppen = {};
    for (const [art, r] of Object.entries(R.arten)) if (!m.EIGENE.includes(art)) (gruppen[r.gruppe] ||= []).push([art, r.beschriftung]);
    const zurueck = knopf(T.ein.zurueck, { onclick: () => oeffnen({ vor }) }, 'leise');
    zeige(T.hinz.anderesTitel, zurueck, el('div', { class: 'hz-liste' }, Object.entries(gruppen).map(([g, arten]) => el('section', { 'aria-labelledby': 'h-hinz-' + g }, el('h3', { id: 'h-hinz-' + g }, T.ein.gruppe[g] || g),
      el('ul', null, arten.map(([art, name]) => el('li', null, knopf(name, { onclick: () => m.allgemeineMaske({ art, vorbelegt: vor }) }))))))), vor);
    $('formular').querySelector('.hz-liste button').focus();
  });
}
function zeige(titel, rechts, inhalt, vor) {
  const merker = Object.keys(vor).length ? el('input', { hidden: true, 'data-getippt': '1', 'aria-hidden': 'true', tabindex: '-1' }) : null;
  if (merker) merker.value = '1';                          // Getipptes geht auch hier nicht ohne Rückfrage verloren (dialogschutz.js)
  fenster($('formular'), { klasse: 'hz-fenster', titelId: 'h-hinz', inhalt: el('form', { method: 'dialog' }, el('div', { class: 'hz-kopf' }, el('h2', { id: 'h-hinz' }, titel), rechts), merker, inhalt) });
}
