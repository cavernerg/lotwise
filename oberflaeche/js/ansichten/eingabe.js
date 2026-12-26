// Eintragen von Hand: Kauf und Verkauf, Dividende und Zinsen, dazu EINE allgemeine Maske für alle übrigen Arten (Felder aus
// GET /api/regeln). Alle drei prüfen über POST /api/buchungen?pruefen=1 (Doppelte, Vorschau in der eingestellten Folge, zu viele
// Stücke) und speichern mit dem datenstand der Prüfung. Bearbeiten eines Kaufs = Korrekturen.
import { $, el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { D, EINST, liste, papier } from '../daten.js';
import { cls, datum, eur, heute, stk, zahlText } from '../format.js';
import { mit } from '../laden.js';
import { strich } from '../rechnen.js';
import { gehe } from '../zustand.js';
import { T } from '../texte.js';
import { knopf } from '../ui/bausteine.js';
import { fehlerAmKnopf, fehlerBand, zahlFeld } from '../ui/felder.js';
import { amFeld, beanstanden, fuss, oeffnen, vomServer, warten, zusammenfassung } from '../ui/maske.js';
import { felderText, fehlerText, toast } from '../ui/meldung.js';
import { depotFeld } from '../ui/depotfeld.js';
import { rechnung } from '../ui/rechnung.js';
import { buchungZurueck, korrekturenZurueck, neuLaden } from './aktionen.js';
import { menge } from './kaeufe.js';
import { gegenueber, klaerung } from './fragebild.js';
import { ergebnis } from './fragen.js';

const ISIN = /^[A-Z]{2}[A-Z0-9]{9}[0-9]$/;
export const WAEHRUNGEN = ['EUR', 'USD', 'CHF', 'GBP', 'JPY', 'CAD', 'DKK', 'SEK', 'NOK'];
let regelnCache = null;
export const regeln = () => regelnCache || (regelnCache = api('/api/regeln').catch(e => { regelnCache = null; throw e; }));
// Arten mit eigenem Formular; alle übrigen stehen unter „Etwas anderes“
const ERTRAG = ['dividende', 'ausschuettung', 'kupon'];
export const EIGENE = ['kauf', 'verkauf', ...ERTRAG];

// Papiersuche als Combobox: Die Liste kommt erst beim Tippen (oder mit Pfeil nach unten), höchstens sechs Treffer, der Bestand
// zuerst, Papiere ohne Namen zuletzt; der letzte Eintrag legt ein neues Papier an (nicht, wenn nur der Bestand zur Wahl steht)
const TREFFER = 6;
export function papierWahl({ wert = '', nurBestand = () => false, gewaehlt, gesperrt = false, label = T.ein.papier, id = 'papierSuche', name = id === 'papierSuche' ? 'isin' : null }) {
  const lid = id === 'papierSuche' ? 'papierListe' : id + 'Liste';
  const such = el('input', { class: 'feld', id, name, autocomplete: 'off', role: 'combobox', 'aria-expanded': 'false', 'aria-controls': lid, 'aria-autocomplete': 'list', placeholder: T.ein.papierPlatz, value: wert, disabled: gesperrt });
  const ul = el('ul', { class: 'papierliste', id: lid, role: 'listbox', 'aria-label': label, hidden: true });
  const knoten = el('div', { class: 'papierwahl' }, el('label', null, el('span', null, label), such), ul);
  let isin = '', uhr = null, folge = 0;
  const zu = () => { clearTimeout(uhr); folge++; ul.hidden = true; such.setAttribute('aria-expanded', 'false'); such.removeAttribute('aria-activedescendant'); };
  async function zeige() {
    const q = such.value.trim(), nr = ++folge;
    let l = [];
    try { l = (await api('/api/papiere?q=' + encodeURIComponent(q))).papiere.filter(p => !p.ist_index); } catch (e) { l = []; }
    if (nr !== folge) return;
    const namenlos = p => !p.name || p.name === p.isin, geordnet = [...l].sort((a, b) => namenlos(a) - namenlos(b));
    const alle = [...geordnet.filter(p => p.bestand > 0), ...(nurBestand() ? [] : geordnet.filter(p => !(p.bestand > 0)))], da = alle.slice(0, TREFFER);
    const best = da.filter(p => p.bestand > 0), rest = da.filter(p => !(p.bestand > 0));
    const titel = t => el('li', { class: 'kopf', role: 'presentation' }, t);
    const opt = p => el('li', { role: 'option', id: 'opt-' + id + p.isin, 'data-isin': p.isin, 'aria-selected': String(isin === p.isin), onmousedown: e => { e.preventDefault(); waehle(p.isin, p.name || p.isin, p.waehrung, p.art); } },
      el('span', null, p.name || p.isin), el('span', { class: 'muted klein' }, p.isin + (p.bestand > 0 ? ', ' + menge(p.isin, p.bestand) : '')));
    const gross = q.toUpperCase(), fertig = ISIN.test(gross), neu = !nurBestand() && !l.some(p => p.isin === gross);
    ersetze(ul, best.length ? [titel(T.ein.imBestand), best.map(opt)] : null, rest.length ? [titel(T.ein.weitere), rest.map(opt)] : null,
      !alle.length ? titel(nurBestand() ? T.ein.keinBestandPasst : T.ein.nichtsGefunden) : alle.length > TREFFER ? titel(T.ein.mehrTreffer(alle.length - TREFFER)) : null,
      neu ? el('li', { role: 'option', id: 'opt-neu-' + id, 'data-neu': fertig ? gross : '', onmousedown: e => { e.preventDefault(); if (fertig) neuesPapier({ isin: gross }); else neuFragen(q); } },
        el('span', null, T.ein.neuesPapier), fertig ? el('b', null, gross) : null) : null);
    ul.hidden = false; such.setAttribute('aria-expanded', 'true');
  }
  function waehle(i, name, waehrung, art) { isin = i; such.value = name; zu(); gewaehlt(i, waehrung, art); }   // laufende Suche verwerfen
  async function neuesPapier(p) {
    try { const r = await sende('/api/papiere', { papier: p }); waehle(p.isin, r.papier.name || p.isin, r.papier.waehrung || 'EUR'); toast(T.ein.papierAngelegt(p.isin)); await neuLaden(); return true; }
    catch (e) { if (e.status === 409) { waehle(p.isin, p.name || p.isin, 'EUR'); return true; } fehlerAmKnopf(e); return false; }
  }
  // neues Papier ohne ISIN in der Suche: nach ISIN und Namen fragen, gleich unter dem Feld
  function neuFragen(q) {
    zu();
    const alt = knoten.querySelector('.hz-neu'); if (alt) alt.remove();
    const fIsin = el('input', { class: 'feld', autocomplete: 'off', maxlength: 20 }), fName = el('input', { class: 'feld', autocomplete: 'off', value: q });
    const satz = el('span', { class: 'feldfehler', id: id + 'NeuSatz', role: 'alert' });
    const anlegen = async () => {
      const i = fIsin.value.trim().toUpperCase();
      if (!ISIN.test(i)) { satz.textContent = T.ein.neuIsinFalsch; fIsin.classList.add('fehler'); fIsin.setAttribute('aria-invalid', 'true'); fIsin.setAttribute('aria-describedby', satz.id); fIsin.focus(); return; }
      if (await neuesPapier({ isin: i, ...(fName.value.trim() ? { name: fName.value.trim() } : {}) })) { box.remove(); such.focus(); }
    };
    const box = el('div', { class: 'hz-neu', role: 'group', 'aria-label': T.ein.neuesPapier, onkeydown: e => { if (e.key === 'Enter' && e.target.matches('input')) { e.preventDefault(); anlegen(); } } },
      el('label', null, el('span', null, T.ein.neuIsin), fIsin), el('label', null, el('span', null, T.ein.neuName), fName), satz,
      el('div', { class: 'knopfreihe' }, knopf(T.ein.neuAnlegen, { onclick: anlegen }), knopf(T.akt.abbrechen, { onclick: () => { box.remove(); such.focus(); } }, 'leise')));
    knoten.append(box); fIsin.focus();
  }
  if (!gesperrt) {
    such.addEventListener('input', () => { isin = ''; gewaehlt('', null); clearTimeout(uhr); if (such.value.trim()) uhr = setTimeout(zeige, 150); else zu(); });
    such.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== such) zu(); }, 120));
    such.addEventListener('keydown', e => {
      const opts = [...ul.querySelectorAll('[role=option]')]; let i = opts.findIndex(o => o.classList.contains('akt'));
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); if (ul.hidden) { zeige(); return; }
        i = Math.max(0, Math.min(opts.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)));
        opts.forEach(o => o.classList.remove('akt'));
        if (opts[i]) { opts[i].classList.add('akt'); such.setAttribute('aria-activedescendant', opts[i].id); opts[i].scrollIntoView({ block: 'nearest' }); }
      } else if (e.key === 'Enter' && i >= 0 && !ul.hidden) { e.preventDefault(); opts[i].dispatchEvent(new MouseEvent('mousedown')); }
      else if (e.key === 'Escape' && !ul.hidden) { e.preventDefault(); e.stopPropagation(); zu(); }
    });
  }
  return { knoten, isin: () => isin, setze: (i, name) => { isin = i; such.value = name; }, input: such };
}

// ---------- Gemeinsames der drei Formulare ----------
export const feld = (label, ...inhalt) => el('label', null, el('span', null, label), inhalt);
const hilfe = text => el('span', { class: 'hilfe' }, text);
// Beim Wechsel der Art mitgenommene Angaben gelten als getippt: Schließen fragt auch dann nach (dialogschutz.js)
export function mitgenommen(vor) {
  if (!vor || !Object.keys(vor).length) return null;
  const f = el('input', { hidden: true, 'data-getippt': '1', 'aria-hidden': 'true', tabindex: '-1' });
  f.value = '1';
  return f;
}
const gefuellt = o => Object.fromEntries(Object.entries(o).filter(([, w]) => w != null && w !== '' && w !== 0));
// Kopf: Titel und „Zurück“ zum ersten Schritt; schon Getipptes geht mit
export const kopf = (titel, vor) => el('div', { class: 'hz-kopf' }, el('h2', { id: 'h-ein' }, titel),
  vor ? knopf(T.ein.zurueck, { onclick: () => mit('hinzufuegen', m => m.oeffnen({ vor: gefuellt(vor()) })) }, 'leise') : null);
export const zeigen = (form, fokus) => oeffnen($('formular'), { klasse: 'eingabe hz-form fester-fuss', titelId: 'h-ein', inhalt: form, fokus });
const zuVielSatz = (b, pr) => T.ein.zuViel(datum(b.datum), stk(Math.max(0, Math.round((b.stueck - pr.ueberverkauf.fehlend) * 1e6) / 1e6)));
// „Ist das ein weiterer Kauf?“ im Aufbau jeder Frage: was gerade eingegeben ist, was schon eingetragen ist, der Zweifel, zwei Antworten
// mit ihrem Ergebnis. Treffer blockieren nicht.
function doppeltFrage(treffer, b, ja, nein) {
  const D_ = T.ein.doppelt, t = treffer[0], menge = x => x.stueck ? [{ feld: 'stueck', typ: 'stueck', wert: x.stueck }] : [];
  const angaben = (x, isin) => [{ feld: 'art', typ: 'art', wert: x.art }, isin && { feld: 'name', typ: 'text', wert: papier(isin).name }, { feld: 'datum', typ: 'tag', wert: x.datum }, ...menge(x), x.netto != null && { feld: 'betrag', typ: 'betrag', wert: Math.abs(x.netto) }].filter(Boolean);
  const [neu, alt] = gegenueber(angaben(b, b.isin), angaben(t, t.isin || b.isin)), beleg = x => ({ feld: 'beleg', typ: 'text', wert: x.mit_beleg ? T.ein.vorhanden : T.beleg.fehlt });
  const weiterer = { id: 'weiterer', name: T.vorschlag.eintragen(ergebnis(b)), zeile: T.ein.doppeltJaZeile, tun: ja }, zurueck = { id: 'zurueck', name: T.ein.doppeltNein, zeile: T.ein.doppeltNeinZeile, tun: nein };
  // passt Tag, Stück und Betrag (bis auf Cent), ist es fast immer derselbe Vorgang: dann empfiehlt Lotwise, nichts einzutragen; sonst weiß es nur der Nutzer
  return klaerung({ class: 'hz-doppelt', role: 'alert', titel: t.art === b.art && D_[b.art] || D_.sonst,
    quelle: { art: 'eingabe', angaben: neu, dokumente: [] }, eintrag: { eintraege: [{ angaben: [...alt, beleg(t)] }], weitere: treffer.length - 1 }, satz: T.ein.doppeltSatz, mehr: T.ein.doppeltMehr,
    antworten: t.stufe === 'passt' ? [{ ...zurueck, art: 'haupt' }, weiterer] : [weiterer, zurueck] });
}
// Prüfen beim Server, Nachfrage bei möglichen Doppelten, Speichern. offen() nennt, was fehlt oder nicht stimmt, in der Reihenfolge der
// Felder: [{ feld, name, satz, falsch }]; buchung() liefert die Buchung oder null. Der Knopf bleibt immer bedienbar. ohnePruefung: Das
// Speichern prüft selbst; nachfrage(fehler, buchung, ja, nein) macht aus seiner Antwort eine Rückfrage, ja speichert trotzdem.
export function ablauf({ form, sp, fuss, summe, df, offen, buchung, geprueft = () => {}, speichern, ohnePruefung = false, nachfrage = () => null, beschriftung = {}, feldnamen = {} }) {
  const band = el('div', { class: 'band-platz' }), warnBox = el('div', { id: 'warnBox' });
  const st = { nr: 0, uhr: null, pr: null, gezeigt: false, laeuft: false, server: [] };
  const schluessel = b => JSON.stringify([b, df.zusatz()]);
  const nennen = l => {
    st.server = st.server.filter(x => (form.querySelector(`[name="${x.feld}"]`) || {}).serverfehler);
    summe.zeige([...l, ...st.server], form);
  };
  // Der Server lehnt ab: sein Satz steht am Feld, nur was zu keinem Feld gehört, im Band. fokus: erst nach dem Drücken auf Speichern
  const abgelehnt = (felder, fokus) => {
    const { am, rest } = vomServer(form, felder, feldnamen);
    st.server = am; st.gezeigt = true;
    if (fokus) beanstanden(form, am, summe); else { summe.zeige(am, form); for (const x of am) amFeld(form, x.feld, x.satz); }
    if (!am.length || Object.keys(rest).length) ersetze(band, fehlerBand(felderText(rest, beschriftung) || T.meldung.regel));
  };
  const frageWeg = () => { ersetze(warnBox); fuss.hidden = false; };
  const fragen = knoten => { ersetze(warnBox, knoten); fuss.hidden = true; warnBox.scrollIntoView({ block: 'nearest' }); (warnBox.querySelector('[data-antwort=zurueck]') || warnBox.querySelector('.knopf')).focus({ preventScroll: true }); };
  const zurueck = () => { frageWeg(); sp.focus(); };
  const geaendert = l => { if (st.gezeigt) nennen(l); frageWeg(); };
  // nach jeder Eingabe; geprüft wird kurz danach, wenn alles dasteht
  function neu() {
    const l = offen(), b = l.length ? null : buchung();
    geaendert(l);
    clearTimeout(st.uhr);
    if (ohnePruefung) return;
    if (!b) { st.nr++; st.pr = null; ersetze(band); geprueft(null); return; }
    const uhr = st.uhr = setTimeout(async () => { await df.bereit; if (uhr === st.uhr && !offen().length) pruefen(buchung()); }, 250);      // ohne Depotliste fehlte der Prüfung das Depot
  }
  async function pruefen(b) {
    const nr = ++st.nr;
    clearTimeout(st.uhr); st.uhr = null;
    let pr, fehler = null;
    try { pr = await sende('/api/buchungen?pruefen=1', { buchung: b, ...df.zusatz() }); } catch (e) { fehler = e; }
    if (nr !== st.nr) return null;
    ersetze(band); st.pr = null;
    if (fehler) { geprueft(null); ersetze(band, fehlerBand(fehlerText(fehler))); return null; }
    if (!pr.gueltig) abgelehnt(pr.fehler, false);
    geprueft(pr, b);
    return st.pr = { ...pr, schluessel: schluessel(b) };
  }
  async function absenden(ja = false) {
    if (st.laeuft) return;
    st.laeuft = true;
    await df.bereit;      // vorher weiß das Feld weder sein Depot noch, dass eines fehlt
    st.laeuft = false;
    const l = offen();
    if (l.length) {
      st.gezeigt = true; st.server = []; beanstanden(form, l, summe);
      return;
    }
    const b = buchung();
    if (!b) return;
    st.laeuft = true; ersetze(band);
    const wieder = warten(sp, T.wartet.speichern);
    try {
      if (ohnePruefung) { await speichern(b, ja); return; }
      const pr = st.pr && st.pr.schluessel === schluessel(b) ? st.pr : await pruefen(b);
      if (!pr) return;
      if (!pr.gueltig) { abgelehnt(pr.fehler, true); return; }
      if (pr.ueberverkauf) { const f = form.querySelector('[name=stueck]'); if (f) f.focus(); return; }
      if (pr.treffer && pr.treffer.length && !ja) {
        fragen(doppeltFrage(pr.treffer, b, () => absenden(true), zurueck));
        return;
      }
      await speichern(b, pr);
    } catch (e) {
      const frage = nachfrage(e, b, () => absenden(true), zurueck);
      if (frage) fragen(frage);
      else if (e.grund === 'veraltet') { frageWeg(); await pruefen(b); ersetze(band, fehlerBand(T.ein.veraltet)); }
      else if (Object.keys(e.felder || {}).length) abgelehnt(e.felder, true);
      else { ersetze(band, fehlerBand(fehlerText(e))); band.scrollIntoView({ block: 'center' }); }
    } finally { st.laeuft = false; wieder(); }
  }
  form.onsubmit = e => { e.preventDefault(); absenden(); };
  return { neu, geaendert: () => geaendert(st.gezeigt ? offen() : []), knoten: [warnBox, band] };
}
export const speichernKnopf = text => el('button', { type: 'submit', class: 'knopf haupt', id: 'speichern', 'data-schreibt': '', 'aria-describedby': 'esFehlt' }, text);
export const fussEl = (summe, sp) => fuss(summe, knopf(T.akt.abbrechen, { onclick: () => $('formular').close('ab') }, 'leise'), sp);
// Zahlenfelder [feld, name, mehrAlsNull], die etwas enthalten, aber keine brauchbare Zahl
export function falsche(felder) {
  const aus = [];
  for (const [f, name, mehrAlsNull] of felder) {
    const r = f.lesen();
    if (r.leer || r.ok && !(r.wert === 0 && mehrAlsNull)) continue;
    aus.push({ feld: f.input.name, name, falsch: true, satz: r.ok ? T.ein.amFeldNull : null });     // sonst steht der Grund schon am Feld
  }
  return aus;
}
export function depotFehlt(df) {
  if (!df.fehlt()) return [];
  const f = df.zusatz().depot_neu === '' ? 'depot_neu' : 'depot';
  return [{ feld: f, name: df.fehltName(), satz: T.ein.amFeld[f] }];
}
// Aufstellung unter den Feldern. Fehlt ein Betrag, bleiben er und die Summe leer und gestrichelt; der Satz sagt, worauf sie wartet.
function aufstellung(zeilen, name, summe) {
  const da = zeilen.filter(Boolean), kopfteil = { name: T.ein.rechnungAria, balken: false, farbig: false };
  if (summe == null || da.some(z => z.wert == null)) return rechnung({ ...kopfteil, zeilen: [...da, { name, wert: null, klasse: 'su' }] });
  return rechnung({ ...kopfteil, zeilen: da, summe: { name, wert: summe, strich: strich({ umfang: 'neutral' }) } });
}
const betragVon = f => { const r = f.lesen(); return r.ok ? r.wert : r.leer ? 0 : null; };

// ---------- Kauf und Verkauf ----------
// Vorschau des Verkaufs in der eingestellten Folge
function vorschauBox(pr) {
  const folge = pr.folge || EINST.verbrauchsfolge || 'fifo';
  let gs = 0, offen = false;
  const zeilen = pr.vorschau.map(v => {
    if (v.gewinn == null) offen = true; else gs += v.gewinn;
    return el('tr', null, el('th', { scope: 'row' }, T.ein.kaufVom(datum(v.kaufdatum))), el('td', { class: 'n' }, stk(v.stueck)), el('td', { class: 'n' }, v.einstand_anteil == null ? T.akt.offen : eur(v.einstand_anteil)),
      el('td', { class: 'n ' + cls(v.gewinn) }, v.gewinn == null ? '–' : eur(v.gewinn, 2, true)));
  });
  const k = (t, n = 'n') => el('th', { scope: 'col', class: n }, t);
  return el('div', { class: 'fifo' }, el('p', null, el('b', null, T.ein.zuerst(datum(pr.vorschau[0].kaufdatum))), ' ', T.ein.trifft(T.einst.folgeKurz[folge] || folge), folge !== 'fifo' ? ' ' + T.ein.bankFifo : null),
    el('table', { class: 't', 'aria-label': T.ein.vorschauAria }, el('thead', null, el('tr', null, k(T.ein.kaufKopf, null), k(T.ein.stueck), k(T.ein.einstandAnteil), k(T.ein.gewinnNach))), el('tbody', null, zeilen),
      pr.vorschau.length > 1 ? el('tfoot', null, el('tr', null, el('th', { scope: 'row' }, T.ein.zusammen), el('td', { class: 'n' }, stk(pr.vorschau.reduce((s, v) => s + v.stueck, 0))), el('td'),
        el('td', { class: 'n ' + cls(gs) }, offen ? '–' : eur(gs, 2, true)))) : null));
}

// opt: { richtung: 'kauf' | 'verkauf' | 'ertrag', vor: mitgenommene Angaben } oder { bearbeite: Tranche } für einen Kauf von Hand
export function eingabeDialog(opt = {}) {
  if (opt.richtung === 'ertrag') return ertragDialog(opt.vor);
  const t0 = opt.bearbeite || null, vor = opt.vor || {}, kauf = opt.richtung !== 'verkauf', sg = kauf ? 1 : -1;
  const st = { isin: t0 ? t0.isin : vor.isin || '', zuletzt: 'kurs', prozent: !!(t0 && t0.einheit === 'prozent'), auf: '' };
  const sp = speichernKnopf(t0 ? T.ein.aenderungSpeichern : kauf ? T.ein.kaufSpeichern : T.ein.verkaufSpeichern);
  const fifoBox = el('div', { id: 'fifoBox' }), rechnungBox = el('div', { id: 'rechnung' });
  const kursNeu = () => { st.zuletzt = 'kurs'; neu(); }, w0 = k => t0 ? t0[k] : vor[k] ?? null;
  const fStueck = zahlFeld({ name: 'stueck', art: 'stueck', label: T.ein.stueck, pflicht: true, wert: w0('stueck'), beiAenderung: kursNeu });
  const fKurs = zahlFeld({ name: 'kurs', art: 'kurs', label: null, pflicht: true, wert: w0('kurs'), beiAenderung: kursNeu });
  const fDev = zahlFeld({ name: 'devkurs', art: 'kurs', label: null, wert: vor.devkurs ?? null, beiAenderung: kursNeu });
  const fGeb = zahlFeld({ name: 'gebuehren', label: T.ein.gebuehren, platz: '0,00', wert: w0('gebuehren'), beiAenderung: () => neu() });
  const fSt = zahlFeld({ name: 'steuern', label: T.ein.steuern, platz: '0,00', wert: w0('steuern'), beiAenderung: () => neu() });
  // Stückzinsen (api_formate 1.1): nur bei Anleihen
  const fSz = zahlFeld({ name: 'stueckzinsen', label: T.ein.stueckzinsen, platz: '0,00', wert: w0('stueckzinsen'), beiAenderung: () => neu() });
  const anleihe = a => a === 'Anleihe' || (a == null && !!st.isin && papier(st.isin).art === 'Anleihe');
  fSz.knoten.hidden = !anleihe();
  if (!t0) st.prozent = anleihe();
  const fGes = zahlFeld({ name: 'gesamt', label: null, klasse: 'gesamt', wert: t0 ? t0.einstand : null, beiAenderung: () => { st.zuletzt = 'gesamt'; neu(); } });
  const waehrung = el('select', { class: 'feld', name: 'waehrung', onchange: () => neu() }, WAEHRUNGEN.map(w => el('option', { selected: (w0('kurs_waehrung') || 'EUR') === w }, w)));
  const kursLabel = el('span', null), devLabel = el('span', null);
  const devisen = el('label', { hidden: true }, devLabel, fDev.input, fDev.frage);
  const dat = el('input', { class: 'feld', type: 'date', name: 'datum', value: t0 ? t0.eingang || t0.datum : vor.datum || '', max: heute(), required: true, oninput: () => neu() });
  const notiz = el('input', { class: 'feld', name: 'notiz', maxlength: '2000', value: w0('notiz') || '' });
  const df = depotFeld({ vorgabe: t0 ? t0.depot : null, anlegen: !t0, beiAenderung: () => neu() });
  const pw = papierWahl({ wert: st.isin ? papier(st.isin).name || st.isin : '', nurBestand: () => !kauf, gesperrt: !!t0,
    gewaehlt: (i, w, a) => { st.isin = i; if (w) waehrung.value = WAEHRUNGEN.includes(w) ? w : 'EUR'; st.prozent = !!i && anleihe(a); fSz.knoten.hidden = !st.prozent; neu(); } });
  const weitere = el('details', { class: 'auf weitere' }, el('summary', null, T.ein.weitereAngaben), el('div', { class: 'hz-felder' },
    feld(T.ein.waehrung, waehrung), devisen, kauf ? fSt.knoten : null, fSz.knoten,
    feld(kauf ? T.ein.gesamtKauf : T.ein.gesamtVerkauf, fGes.input, fGes.frage, hilfe(T.ein.gesamtHilfe)), feld(T.ein.notiz, notiz)));
  const summe = zusammenfassung(), fussZ = fussEl(summe, sp), form = el('form', { method: 'dialog', id: 'einForm', novalidate: true, 'aria-labelledby': 'h-ein' });

  function werte() {
    const w = waehrung.value;
    return { isin: st.isin || pw.isin(), datum: dat.value, stueck: fStueck.wert(), kurs: fKurs.wert(), waehrung: w, devkurs: w === 'EUR' ? 1 : fDev.wert(), gebuehren: fGeb.wert() || 0, steuern: fSt.wert() || 0,
      stueckzinsen: fSz.knoten.hidden ? 0 : fSz.wert() || 0, gesamt: fGes.wert(), notiz: notiz.value.trim() };
  }
  const ausGesamt = () => st.zuletzt === 'gesamt' && !fGes.lesen().leer;
  function offen() {
    const v = werte(), l = [], fremd = v.waehrung !== 'EUR', fehlt = (f, name) => l.push({ feld: f, name, satz: T.ein.amFeld[f] });
    if (!v.isin) fehlt('isin', T.ein.papier);
    if (!v.datum) fehlt('datum', T.ein.tag);
    if (fStueck.lesen().leer) fehlt('stueck', T.ein.stueck);
    if (fKurs.lesen().leer && !ausGesamt()) fehlt('kurs', T.ein.kursOderGesamt);
    if (!t0) l.push(...depotFehlt(df));
    if (fremd && fDev.lesen().leer) fehlt('devkurs', T.ein.devisenkurs);
    return [...l, ...falsche([[fStueck, T.ein.stueck, true], [fKurs, T.ein.kurs, true], [fGeb, T.ein.zeileGebuehren], [fSt, T.ein.zeileSteuern], ...(fremd ? [[fDev, T.ein.devisenkurs, true]] : []),
      ...(fSz.knoten.hidden ? [] : [[fSz, T.ein.zeileStueckzinsen]]), ...(ausGesamt() ? [[fGes, T.ein.gesamtbetrag]] : [])])];
  }
  // Buchung in API-Form (Geldsatz: Zugang netto = brutto + Gebühren + Steuern, Abgang netto = brutto − Gebühren − Steuern)
  function buchung() {
    const v = werte(), nebenCt = Math.round(v.gebuehren * 100) + Math.round(v.steuern * 100), szCt = Math.round(v.stueckzinsen * 100);
    let bruttoCt, nettoCt, kurs = v.kurs;
    if (st.zuletzt === 'gesamt' && v.gesamt != null && v.stueck > 0 && v.devkurs > 0) {
      nettoCt = Math.round(v.gesamt * 100); bruttoCt = nettoCt - szCt - sg * nebenCt;
      kurs = Math.round(bruttoCt / 100 * v.devkurs / v.stueck * (st.prozent ? 100 : 1) * 1e6) / 1e6;
    } else if (v.stueck > 0 && v.kurs > 0 && v.devkurs > 0) {
      bruttoCt = Math.round(v.stueck * v.kurs / v.devkurs / (st.prozent ? 100 : 1) * 100); nettoCt = bruttoCt + szCt + sg * nebenCt;
    } else return null;
    const b = { art: kauf ? 'kauf' : 'verkauf', isin: v.isin, datum: v.datum, stueck: v.stueck, kurs, kurs_waehrung: v.waehrung, brutto: bruttoCt / 100, gebuehren: v.gebuehren, steuern: v.steuern, netto: nettoCt / 100, notiz: v.notiz || null };
    if (szCt) b.stueckzinsen = szCt / 100;
    if (!t0 && df.wert()) b.depot = df.wert();
    if (st.prozent) b.einheit = 'prozent';   // Anleihe: Stück = Nennwert in €, Kurs in %
    if (v.waehrung !== 'EUR') b.devisenkurs = v.devkurs;
    return b;
  }
  function neu() {
    const v = werte(), b = buchung(), euro = v.waehrung === 'EUR';
    devisen.hidden = euro;
    devLabel.textContent = T.ein.devisen(v.waehrung);
    kursLabel.textContent = T.ein.kursIn(st.prozent ? T.ein.prozent : euro ? T.ein.euro : v.waehrung);
    // was gebraucht wird, ist nicht versteckt; wer den Teil danach zuklappt, behält recht
    const auf = !devisen.hidden + '|' + !fSz.knoten.hidden;
    if (auf !== st.auf && auf !== 'false|false') weitere.open = true;
    st.auf = auf;
    if (b && st.zuletzt === 'gesamt' && document.activeElement !== fKurs.input) { fKurs.input.value = zahlText(b.kurs, 2); fKurs.pruefe(); }
    if (b && st.zuletzt !== 'gesamt' && document.activeElement !== fGes.input) { fGes.input.value = zahlText(b.netto, 2); fGes.pruefe(); }
    const ohneKurs = !(v.kurs > 0) && !(ausGesamt() && v.gesamt != null), wartet = !(v.stueck > 0) ? (ohneKurs ? 'beides' : 'stueck') : ohneKurs ? 'kurs' : 'devkurs';
    const geb = betragVon(fGeb), steuern = betragVon(fSt), sz = fSz.knoten.hidden ? 0 : betragVon(fSz);
    ersetze(rechnungBox, aufstellung([
      { name: T.ein.stueckMalKurs, wert: b ? b.brutto : null, art: 'grund',
        sub: b ? T.ein.malText(stk(b.stueck), zahlText(b.kurs, 2), st.prozent ? '%' : euro ? '€' : v.waehrung, euro ? '' : zahlText(v.devkurs, 4)) : T.ein.wartet[wartet] },
      sz !== 0 ? { name: T.ein.zeileStueckzinsen, wert: sz } : null,
      { name: T.ein.zeileGebuehren, wert: geb == null ? null : sg * geb },
      steuern !== 0 || !kauf ? { name: T.ein.zeileSteuern, wert: steuern == null ? null : sg * steuern } : null], kauf ? T.ein.kaufpreis : T.ein.ausgezahlt, b && b.netto));
    lauf.neu();
  }
  const lauf = ablauf({ form, sp, fuss: fussZ, summe, df, offen, buchung, ohnePruefung: !!t0, feldnamen: { devisenkurs: 'devkurs', kurs_waehrung: 'waehrung' },
    geprueft: (pr, b) => {
      ersetze(fifoBox);
      if (!pr || !pr.gueltig) return;
      if (pr.ueberverkauf) ersetze(fifoBox, fehlerBand(zuVielSatz(b, pr)));
      else if (pr.vorschau && pr.vorschau.length) ersetze(fifoBox, vorschauBox(pr));
      else if (pr.einstand_vorschlag && kauf) ersetze(fifoBox, el('p', { class: 'hilfe' }, T.ein.vorschlag(eur(pr.einstand_vorschlag.wert))));
    },
    speichern: async (b, pr) => {
      const dlg = $('formular');
      if (t0) { await korrigieren(t0, b); dlg.close('ok'); return; }
      const r = await sende('/api/buchungen', { buchung: b, datenstand: pr.datenstand, ...df.zusatz() }), id = r.buchung.id;
      dlg.close('ok');
      toast((kauf ? T.ein.kaufGespeichert : T.ein.verkaufGespeichert)(papier(b.isin).name, stk(b.stueck)), () => buchungZurueck(id));
      await neuLaden();
      gehe({ k: kauf ? String(id) : '', sel: '' }, false, 'papier', b.isin);
    } });
  const mitnehmen = () => {
    const v = werte(), fremd = v.waehrung !== 'EUR';
    return { isin: v.isin, stueck: v.stueck, kurs: v.kurs, kurs_waehrung: fremd ? v.waehrung : null, devkurs: fremd ? v.devkurs : null, gebuehren: v.gebuehren, steuern: v.steuern, stueckzinsen: v.stueckzinsen, notiz: v.notiz, datum: v.datum || null };
  };
  ersetze(form, kopf(t0 ? T.ein.bearbeitenTitel(kauf ? T.art.kauf : T.art.verkauf) : kauf ? T.ein.kaufTitel : T.ein.verkaufTitel, t0 ? null : mitnehmen), t0 ? null : mitgenommen(vor), pw.knoten,
    el('div', { class: 'hz-felder' }, feld(T.ein.tag, dat), fStueck.knoten, el('label', null, kursLabel, fKurs.input, fKurs.frage), fGeb.knoten, kauf ? null : fSt.knoten, t0 ? null : df.knoten),
    weitere, rechnungBox, fifoBox, el('p', { class: 'hilfe' }, t0 ? T.ein.bearbeitenHilfe : kauf ? T.ein.kaufHilfe : T.ein.verkaufHilfe), lauf.knoten, fussZ);
  zeigen(form, st.isin ? fStueck.input : pw.input);
  neu();
}
// Bearbeiten einer Handeingabe: nur geänderte Felder als Korrekturen
async function korrigieren(t0, b) {
  const { buchung: alt } = await api(`/api/buchungen/${t0.buchung_id}`);
  const aenderungen = {};
  for (const k of ['datum', 'stueck', 'kurs', 'kurs_waehrung', 'devisenkurs', 'stueckzinsen', 'gebuehren', 'steuern', 'netto', 'notiz'])
    if (b[k] !== undefined && JSON.stringify(b[k]) !== JSON.stringify(alt[k] ?? null) && !(b[k] == null && alt[k] == null)) aenderungen[k] = b[k];
  if (!Object.keys(aenderungen).length) { toast(T.ein.keineAenderung); return; }
  const r = await sende(`/api/buchungen/${t0.buchung_id}/korrekturen`, { aenderungen, grund: T.ein.bearbeitetGrund });
  toast(T.ein.geaendert, () => korrekturenZurueck(r.korrekturen));
  await neuLaden();
}

// ---------- Dividende, Ausschüttung, Zinsen ----------
const beschriftungen = R => Object.fromEntries(Object.entries(R.felder).map(([k, f]) => [k, f.beschriftung]));
async function anlegen(b, pr, df, name) {
  const r = await sende('/api/buchungen', { buchung: b, datenstand: pr.datenstand, ...df.zusatz() });
  $('formular').close('ok');
  toast(T.ein.gespeichert(name), () => buchungZurueck(r.buchung.id));
  await neuLaden();
}
// opt wie in der allgemeinen Maske: Beantwortet das Fenster eine Frage, stehen alle Arten zur Wahl; eine andere Art öffnet die allgemeine
// Maske und umgekehrt. So sieht „Dividende eintragen“ auf jedem Weg gleich aus.
async function ertragDialog(vor = {}, opt = {}) {
  const { titel = null, speichern = null, depot = {} } = opt;
  let R;
  try { R = await regeln(); } catch (e) { fehlerAmKnopf(e); return; }
  // nennt der Beleg nur den ausgezahlten Betrag, oder geht die Rechnung mit ihm nicht auf, gilt er
  const nurNetto = vor.netto != null && (vor.brutto == null || Math.abs(vor.brutto - (vor.steuern || 0) - (vor.gebuehren || 0) - vor.netto) > 0.004);
  const st = { isin: vor.isin || '', zuletzt: nurNetto ? 'netto' : 'brutto' }, name = () => R.arten[artSel.value].beschriftung;
  const artSel = el('select', { class: 'feld', name: 'art', onchange: () => { if (!ERTRAG.includes(artSel.value)) { allgemeineMaske({ ...opt, art: artSel.value, vorbelegt: { ...vor, ...mitnehmen(), art: artSel.value } }); return; } baueWeitere(); neu(); } },
    (opt.alleArten ? Object.keys(R.arten) : ERTRAG).map(a => el('option', { value: a, selected: a === vor.art }, R.arten[a].beschriftung)));
  const pw = papierWahl({ wert: st.isin ? papier(st.isin).name || st.isin : '', gewaehlt: i => { st.isin = i; neu(); } });
  const dat = el('input', { class: 'feld', type: 'date', name: 'datum', value: vor.datum || '', max: heute(), required: true, oninput: () => neu() });
  const zahl = (n, label, wert = null, mehr = {}) => zahlFeld({ name: n, label, platz: '0,00', wert, beiAenderung: () => neu(), ...mehr });
  const fBrutto = zahl('brutto', T.ein.vorSteuernFeld, vor.brutto, { platz: '', beiAenderung: () => { st.zuletzt = 'brutto'; neu(); } });
  const fSteuern = zahl('steuern', T.ein.steuern, vor.steuern), fGeb = zahl('gebuehren', T.ein.gebuehren, vor.gebuehren);
  const fNetto = zahl('netto', T.ein.nurAusgezahlt, nurNetto ? vor.netto : null, { platz: '', beiAenderung: () => { st.zuletzt = 'netto'; neu(); } });
  fNetto.knoten.append(hilfe(T.ein.nurAusgezahltHilfe));
  // einzelne Steuern: gespeichert wird ihre Summe
  const einzeln = Object.entries(T.ein.steuer).map(([k, label]) => zahl('steuer_' + k, label, null, { beiAenderung: () => {
    const w = einzeln.map(f => f.lesen());
    if (w.every(r => r.ok || r.leer)) fSteuern.setze(Math.round(w.reduce((s, r) => s + (r.wert || 0), 0) * 100) / 100);
    neu();
  } }));
  const df = depotFeld({ vorgabe: vor.depot || null, anlegen: !speichern, ...depot, beiAenderung: () => neu() });
  const sp = speichernKnopf(''), summe = zusammenfassung(), fussZ = fussEl(summe, sp), rechnungBox = el('div', { id: 'rechnung' }), weitereBox = el('div', { class: 'hz-felder' });
  const form = el('form', { method: 'dialog', id: 'einForm', novalidate: true, 'aria-labelledby': 'h-ein' });
  const EIGEN = ['isin', 'datum', 'brutto', 'steuern', 'gebuehren', 'netto'];
  let felder = {};
  function baueWeitere() {
    const r = R.arten[artSel.value], bisher = Object.fromEntries(Object.entries(felder).map(([n, f]) => [n, f.lesen()]));
    felder = Object.fromEntries([...r.pflicht, ...r.erlaubt].filter(n => !EIGEN.includes(n)).map(n => [n, feldEl(n, R, false, bisher[n] ?? vor[n])]));
    ersetze(weitereBox, fNetto.knoten, fGeb.knoten, Object.values(felder).map(f => f.knoten));
  }
  function offen() {
    const l = [], fehlt = (f, n) => l.push({ feld: f, name: n, satz: T.ein.amFeld[f] });
    if (!st.isin) fehlt('isin', T.ein.papier);
    if (!dat.value) fehlt('datum', T.ein.tag);
    if (fBrutto.lesen().leer && fNetto.lesen().leer) fehlt('brutto', T.ein.vorSteuern);
    l.push(...depotFehlt(df), ...falsche([[fBrutto, T.ein.vorSteuern], [fSteuern, T.ein.zeileSteuern], ...einzeln.map((f, i) => [f, Object.values(T.ein.steuer)[i]]), [fNetto, T.ein.ausgezahlt], [fGeb, T.ein.zeileGebuehren]]));
    for (const [n, f] of Object.entries(felder)) if (f.lesen() === undefined) l.push({ feld: n, name: R.felder[n].beschriftung, falsch: true, satz: null });
    return l;
  }
  // „Vor Steuern“ und „Ausgezahlt“ rechnen sich gegenseitig aus; es gilt, was zuletzt eingegeben wurde
  function betraege() {
    const s = betragVon(fSteuern), g = betragVon(fGeb), b = fBrutto.wert(), n = fNetto.wert(), rund = v => Math.round(v * 100) / 100;
    if (s == null || g == null) return null;
    if (st.zuletzt === 'netto' && n != null) return { netto: n, steuern: s, gebuehren: g, brutto: rund(n + s + g) };
    return b == null ? null : { brutto: b, steuern: s, gebuehren: g, netto: rund(b - s - g) };
  }
  function buchung() {
    const g = betraege();
    if (!g) return null;
    const b = { art: artSel.value, isin: st.isin, datum: dat.value, brutto: g.brutto, steuern: g.steuern, netto: g.netto };
    if (g.gebuehren) b.gebuehren = g.gebuehren;
    for (const [n, f] of Object.entries(felder)) { const w = f.lesen(); if (w != null && w !== '') b[n] = w; }
    if (df.wert()) b.depot = df.wert();
    return b;
  }
  function neu() {
    form.querySelector('#h-ein').textContent = titel || T.ein.ertragTitel(name()); sp.textContent = T.ein.ertragSpeichern(name());
    const g = betraege();
    if (g && st.zuletzt === 'netto' && document.activeElement !== fBrutto.input) { fBrutto.input.value = zahlText(g.brutto, 2); fBrutto.pruefe(); }
    if (g && st.zuletzt === 'brutto' && document.activeElement !== fNetto.input) { fNetto.input.value = zahlText(g.netto, 2); fNetto.pruefe(); }
    const s = betragVon(fSteuern), geb = betragVon(fGeb);
    ersetze(rechnungBox, aufstellung([{ name: T.ein.vorSteuern, sub: g ? null : T.ein.wartet.brutto, wert: g ? g.brutto : null, art: 'grund' }, { name: T.ein.zeileSteuern, wert: s == null ? null : -s },
      geb !== 0 ? { name: T.ein.zeileGebuehren, wert: geb == null ? null : -geb } : null], T.ein.ausgezahlt, g && g.netto));
    lauf.neu();
  }
  const lauf = ablauf({ form, sp, fuss: fussZ, summe, df, offen, buchung, beschriftung: beschriftungen(R), speichern: async (b, pr) => { if (!speichern) return anlegen(b, pr, df, name()); await speichern(b); if (form.isConnected) $('formular').close('ok'); } });
  weitereBox.addEventListener('input', () => neu()); weitereBox.addEventListener('change', () => neu());
  baueWeitere();
  const mitnehmen = () => ({ isin: st.isin, datum: dat.value || null, brutto: fBrutto.wert(), netto: speichern ? fNetto.wert() : null, steuern: fSteuern.wert(), gebuehren: fGeb.wert(), stueck: felder.stueck && felder.stueck.lesen(), notiz: felder.notiz && felder.notiz.lesen() });
  ersetze(form, kopf(titel || T.ein.ertragTitel(name()), speichern ? null : mitnehmen), speichern ? null : mitgenommen(gefuellt({ ...vor, art: null })), pw.knoten,
    el('div', { class: 'hz-felder' }, feld(T.ein.tag, dat), feld(T.ein.art, artSel), fBrutto.knoten, fSteuern.knoten, df.knoten),
    el('details', { class: 'auf weitere' }, el('summary', null, T.ein.steuernEinzeln), el('p', { class: 'hilfe' }, T.ein.steuernEinzelnHilfe), el('div', { class: 'hz-felder' }, einzeln.map(f => f.knoten))),
    el('details', { class: 'auf weitere', open: nurNetto }, el('summary', null, T.ein.weitereAngaben), weitereBox),
    rechnungBox, el('p', { class: 'hilfe' }, speichern ? T.ein.pruefHilfe : T.ein.ohneBelegHilfe), lauf.knoten, fussZ);
  zeigen(form, st.isin ? fBrutto.input : pw.input);
  neu();
}

// ---------- Allgemeine Maske: Felder und Pflicht aus den Regeln je Art ----------
// Ein Eingang zeigt nur die üblichen Felder, der Rest steht unter „Weitere Angaben“. speichern(buchung) ersetzt POST
// /api/buchungen (z. B. Antwort eines Prüfpunkts); nur ohne speichern führt „Zurück“ zum ersten Schritt. fest: Werte einer Buchung, die
// es schon gibt. Ihre Art und ihr Depot stehen fest und gehen nicht mit; der Vergleich mit Vorhandenem fände nur sie selbst.
const KURZ = { einlieferung: ['isin', 'datum', 'stueck', 'netto', 'kaufdatum', 'notiz'] };
export async function allgemeineMaske({ art = null, vorbelegt = {}, titel = null, speichern = null, depot = {}, waehlen = false, fest = false } = {}) {
  const alsErtrag = a => !fest && ERTRAG.includes(a), ertrag = (a, werte) => ertragDialog({ ...werte, art: a }, { titel, speichern, depot, waehlen, alleArten: true });
  if (alsErtrag(art || vorbelegt.art)) return ertrag(art || vorbelegt.art, vorbelegt);
  let R;
  try { R = await regeln(); } catch (e) { fehlerAmKnopf(e); return; }
  art = art || vorbelegt.art || (waehlen ? '' : 'einlieferung');         // waehlen: Antwort auf eine Frage, die Art weiß nur der Nutzer
  const felderBox = el('div', { class: 'felder-box' }), hilfeEl = el('p', { class: 'hilfe' }), zuViel = el('div'), sp = speichernKnopf(T.ein.speichern), summe = zusammenfassung(), fussZ = fussEl(summe, sp);
  const artSel = el('select', { class: 'feld', name: 'art', disabled: fest, onchange: e => { if (alsErtrag(e.target.value)) { ertrag(e.target.value, { ...vorbelegt, ...mitnehmen() }); return; } art = e.target.value; baue(); } },
    art ? null : el('option', { value: '' }, T.ein.bitteWaehlen), Object.entries(R.arten).map(([a, r]) => el('option', { value: a, selected: a === art }, r.beschriftung)));
  let felder = {};
  const df = fest ? { knoten: null, wert: () => null, fehlt: () => false, zusatz: () => ({}) } : depotFeld({ vorgabe: vorbelegt.depot || null, anlegen: !speichern, ...depot }), namen = { ...beschriftungen(R), datum: T.ein.tag, isin: T.ein.papier };
  function baue() {
    const name = art && R.arten[art].beschriftung;
    if (!titel) form.querySelector('#h-ein').textContent = art ? T.ein.artTitel[art] || T.ein.ertragTitel(name) : T.ein.andereTitel;
    sp.textContent = art && !fest ? T.ein.artSpeichern[art] || T.ein.ertragSpeichern(name) : T.ein.speichern;
    if (!art) { felder = {}; hilfeEl.hidden = true; ersetze(felderBox); return; }
    const r = R.arten[art], alle = [...r.pflicht, ...r.erlaubt.filter(f => !r.pflicht.includes(f))];
    const kurz = KURZ[art], haupt = kurz ? alle.filter(f => kurz.includes(f) || r.pflicht.includes(f)) : alle.filter(f => r.pflicht.includes(f));
    if (r.gruppe === 'konto' && !haupt.includes('unterart')) haupt.splice(1, 0, 'unterart');
    const weitere = alle.filter(f => !haupt.includes(f));
    felder = {};
    namen.netto = T.ein.nettoJe[art] || T.ein.nettoJe[r.gruppe] || namen.netto;   // derselbe Betrag heißt je nach Art anders
    const Rn = { ...R, felder: { ...R.felder, netto: { ...R.felder.netto, beschriftung: namen.netto } } };
    const machen = name => { const w = feldEl(name, Rn, r.pflicht.includes(name) || (name === 'unterart' && r.gruppe === 'konto'), vorbelegt[name], haupt.includes(name)); felder[name] = w; return w.knoten; };
    hilfeEl.textContent = r.hilfe || ''; hilfeEl.hidden = !r.hilfe;
    ersetze(felderBox, el('div', { class: 'hz-felder' }, haupt.map(machen)), weitere.length ? el('details', { class: 'auf weitere' }, el('summary', null, T.ein.weitereAngaben), el('div', { class: 'hz-felder' }, weitere.map(machen))) : null);
  }
  function buchung() {
    const b = fest ? {} : { art };
    for (const [n, f] of Object.entries(felder)) { const w = f.lesen(); if (w != null && w !== '') b[n] = w; }
    if (df.wert()) b.depot = df.wert();
    return b;
  }
  function offen() {
    const l = depotFehlt(df);
    if (!art) return [...l, { feld: 'art', name: T.ein.art, satz: T.feldPflicht.art }];
    const pflicht = R.arten[art].pflicht;
    for (const [n, f] of Object.entries(felder)) {
      const w = f.lesen();
      if (w === undefined) l.push({ feld: n, name: namen[n] || n, falsch: true, satz: null });
      else if (pflicht.includes(n) && (w === null || w === '')) l.push({ feld: n, name: namen[n] || n, satz: ['isin', 'datum', 'stueck'].includes(n) ? T.ein.amFeld[n] : T.feldPflicht[n] || T.ein.amFeldAllg });
    }
    return l;
  }
  const form = el('form', { method: 'dialog', novalidate: true, 'aria-labelledby': 'h-ein' });
  const lauf = ablauf({ form, sp, fuss: fussZ, summe, df, offen, buchung, beschriftung: namen, ohnePruefung: fest,
    speichern: async (b, pr) => { if (speichern) { await speichern(b); if (form.isConnected) $('formular').close('ok'); } else await anlegen(b, pr, df, R.arten[art].beschriftung); },
    geprueft: (pr, b) => ersetze(zuViel, pr && pr.ueberverkauf ? fehlerBand(zuVielSatz(b, pr)) : null) });
  form.addEventListener('input', () => { ersetze(zuViel); lauf.geaendert(); }); form.addEventListener('change', () => lauf.geaendert());
  const mitnehmen = () => { const b = buchung(); return { isin: b.isin, datum: b.datum, stueck: b.stueck, notiz: b.notiz, brutto: b.brutto, steuern: b.steuern, gebuehren: b.gebuehren, ...(speichern && b.netto != null ? { netto: b.netto } : {}) }; };
  ersetze(form, kopf(titel || T.ein.andereTitel, speichern ? null : mitnehmen), speichern ? null : mitgenommen(vorbelegt), feld(T.ein.art, artSel), df.knoten, hilfeEl, felderBox, zuViel,
    el('p', { class: 'hilfe' }, speichern ? T.ein.pruefHilfe : T.ein.ohneBelegHilfe), lauf.knoten, fussZ);
  baue();
  zeigen(form, fest ? felderBox.querySelector('input,select') : artSel);
}
// Ein Feld nach Typ (api_formate.md 2). vorn: steht nicht unter „Weitere Angaben“, dort sagt Freiwilliges es selbst. lesen() → Wert | null (leer) | undefined (ungültig)
function feldEl(name, R, pflicht, vor, vorn = false) {
  const def = R.felder[name] || { typ: 'text', beschriftung: name };
  const euro = def.typ === 'betrag' && !/währung/.test(def.beschriftung) ? T.ein.inEuro(def.beschriftung) : def.beschriftung;
  const label = ({ datum: T.ein.tag, isin: T.ein.papier }[name] || euro) + (vorn && !pflicht ? ' ' + T.ein.freiwillig : '');
  const umf = (inp, lesen) => ({ knoten: feld(label, inp), lesen });
  switch (def.typ) {
    case 'betrag': case 'stueck': case 'zahl': {
      const z = zahlFeld({ name, art: def.typ === 'zahl' ? 'kurs' : def.typ, label, pflicht, wert: vor ?? null });
      return { knoten: z.knoten, lesen: () => { const r = z.lesen(); return r.ok ? r.wert : r.leer ? null : undefined; } };
    }
    case 'datum': { const i = el('input', { class: 'feld', type: 'date', name, value: vor || '', max: name === 'datum' ? heute() : null }); return umf(i, () => i.value || null); }
    case 'zeit': { const i = el('input', { class: 'feld', type: 'time', step: '1', name, value: vor || '' }); return umf(i, () => i.value ? (i.value.length === 5 ? i.value + ':00' : i.value) : null); }
    case 'ja_nein': { const i = el('input', { type: 'checkbox', name, checked: vor ?? true }); return { knoten: el('label', { class: 'schalter' }, i, def.beschriftung), lesen: () => i.checked }; }
    case 'auswahl': { const s = el('select', { class: 'feld', name }, el('option', { value: '' }, '–'), (def.werte || []).map(w => el('option', { value: w, selected: w === vor }, T.werte[w] || w))); return umf(s, () => s.value || null); }
    case 'papier': {
      // gewählt aus der Suche, oder eine ISIN oder WKN so, wie sie dasteht
      const pw = papierWahl({ label, id: 'papier-' + name, name, wert: vor ? papier(vor).name || vor : '', gewaehlt: () => {} });
      if (vor) pw.setze(vor, pw.input.value);
      return { knoten: pw.knoten, lesen: () => { const v = pw.input.value.trim().toUpperCase(); return pw.isin() || (v ? (ISIN.test(v) || /^[A-Z0-9]{6}$/.test(v) ? v : undefined) : null); } };
    }
    case 'buchung': { const i = el('input', { class: 'feld', name, inputmode: 'numeric', value: vor ?? '' }); return umf(i, () => i.value.trim() ? (/^\d+$/.test(i.value.trim()) ? Number(i.value.trim()) : undefined) : null); }
    default: {
      if (name === 'unterart' && R.unterarten_konto) { const s = el('select', { class: 'feld', name }, el('option', { value: '' }, '–'), R.unterarten_konto.map(u => el('option', { value: u.wert, selected: u.wert === vor }, u.beschriftung))); return umf(s, () => s.value || null); }
      const i = el('input', { class: 'feld', name, value: vor || '' }); return umf(i, () => i.value.trim() || null);
    }
  }
}
export { liste };
