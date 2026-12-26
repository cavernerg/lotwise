// Unbekannte Papiere gesammelt prüfen und anlegen (erster Import eines gewachsenen Depots: viele Fragen auf einmal).
// Je Papier eine Zeile mit dem Vorschlag des Servers; vorausgewählt nur vollständige, unvollständige oben mit dem, was fehlt.
// Angelegt werden nur Stammdaten, in Paketen über POST /api/pruefliste/papiere (je Eintrag die Antwort „anlegen“);
// die wartenden Belege laufen danach im Hintergrund und durchlaufen ihre normalen Prüfungen – gebucht wird hier nichts.
import { el, ersetze } from '../dom.js';
import { api } from '../api.js';
import { D } from '../daten.js';
import { T } from '../texte.js';
import { fussNachSchritt, knopf, marke } from '../ui/bausteine.js';
import { alleHaken, auswahlStand, sammelFenster, schliessenFragen } from '../ui/sammel.js';
import { fehlerBand, ladeFehler } from '../ui/felder.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { neuLaden } from './aktionen.js';
import { paketSenden } from './paket.js';
import { nachlauf, neuGefragt } from './pruefung.js';

const ARTEN = ['Aktie', 'ETF', 'Fonds', 'Anleihe', 'Zertifikat', 'Hebelprodukt'];
const PFLICHT = ['name', 'art', 'waehrung'];   // Land ist nur ein leiser Hinweis (Auswertung nach Land), es hindert das Anlegen nicht
const WAEHRUNGEN = ['EUR', 'USD', 'CHF', 'GBP', 'JPY', 'DKK', 'SEK', 'NOK', 'CAD', 'AUD', 'HKD'];
const ZUGLEICH = 4, PAKET = 5;   // je Papier rund 0,8 s bei sehr vielen wartenden Belegen: Pakete zu fünf zeigen den Fortschritt fein genug

export async function papiereDialog() {
  const status = el('p', { class: 'muted klein', role: 'status', 'aria-live': 'polite' }, T.papiere.laedt);
  const koerper = el('tbody');
  const band = el('div', { class: 'band-platz' }), folge = el('p', { class: 'muted klein', hidden: true }, T.papiere.folgeBank);
  const knopfA = knopf(T.papiere.anlegen(0), { disabled: true, 'data-schreibt': '' }, 'haupt');
  const knopfH = knopf(T.papiere.anhalten, { hidden: true }, 'leise');
  const zahl = el('span', { class: 'sammel-zahl' });
  // Schließen mitten im Lauf nur nach Rückfrage; Angelegtes bleibt
  const knopfZ = knopf(T.akt.abbrechen, { onclick: () => schliessen() }, 'leise');
  // „Alle auswählen“ nimmt nur vollständige Zeilen; was man so abwählt, bleibt abgewählt (z.bewusst)
  const waehlbar = z => !z.fertig && !z.schon && !z.fehlt.length && (!z.recht || !!z.stamm);
  const alle = alleHaken(() => zeilen.filter(z => z.haken && waehlbar(z)).map(z => z.haken),
    an => { for (const z of zeilen) if (!z.fertig && !z.schon) { z.haken.checked = an && waehlbar(z); z.bewusst = !an; } zaehle(); }, () => zeilen.filter(z => z.haken && !z.fertig && !z.schon).length);
  const { dlg } = sammelFenster({ titel: T.papiere.titel, text: T.papiere.text, stand: status, alle: alle.knoten, zahl, knoepfe: [knopfZ, knopfH, knopfA], inhalt: [
    el('div', { class: 'tab-scroll' }, el('table', { class: 't papiere' }, el('thead', null, el('tr', null,
      el('th', { class: 'wahl' }, T.papiere.waehlen), ['name', 'isin', 'art', 'waehrung', 'land', 'quelle', 'belege'].map(s => el('th', { class: s === 'belege' ? 'n' : '' }, T.papiere.sp[s])))),
      koerper)), folge, band, el('datalist', { id: 'papierWaehrungen' }, WAEHRUNGEN.map(w => el('option', { value: w })))] });
  let laeuft = false, halt = false, schliessenNach = false, zeilen = [];
  const schliessen = schliessenFragen(dlg, band, T.papiere.schliessenFrage, () => laeuft, () => { halt = true; schliessenNach = true; });

  let liste;
  try { liste = (await api('/api/pruefliste/papiere')).papiere; }
  catch (e) { ersetze(band, ladeFehler(T.laden.papiere, e, () => { dlg.close('wechsel'); papiereDialog(); })); return; }
  zeilen = liste.map(p => ({ p, v: null, fertig: false }));
  const zaehle = () => { const n = zeilen.filter(z => z.haken && z.haken.checked && !z.fertig).length; auswahlStand(zahl, knopfA, n, laeuft); alle.stand(); knopfA.textContent = weiterText ? T.papiere.weiter : T.papiere.anlegen(n); };
  let weiterText = false;

  // Vorschläge holen (der Server fragt je ISIN die Kursquelle), höchstens vier zugleich
  let geholt = 0;
  status.textContent = T.papiere.vorschlaege(0, zeilen.length);
  const warte = [...zeilen];
  await Promise.all(Array.from({ length: ZUGLEICH }, async () => {
    for (let z; (z = warte.shift());) {
      const k = z.p.isin || z.p.wkn;
      if (!k) z.v = {};
      else try { await api(`/api/papiere/${encodeURIComponent(k)}`); z.v = null; z.schon = true; }
      catch (e) { z.v = e.status === 404 ? ((e.daten && e.daten.vorschlag) || {}) : {}; }
      status.textContent = T.papiere.vorschlaege(++geholt, zeilen.length);
    }
  }));
  for (const z of zeilen) {
    const v = z.v || {};
    z.werte = { name: v.name || z.p.bankname || '', art: v.art || '', land: v.land || '', waehrung: v.waehrung || '', kursquelle: v.kursquelle || 'bank',
      symbol: v.symbol || null, anlageklasse: v.anlageklasse || null, branche: v.branche || null };
    // warum etwas fehlt: ohne Treffer bei Yahoo kein Symbol, keine Währung, keine Art aus dem Kurs; die Kurse kommen dann aus den Bankbelegen
    z.grund = !z.p.isin ? T.papiere.nurWkn : !v.symbol ? T.papiere.yahooUnbekannt : '';
    z.fehlt = PFLICHT.filter(k => !z.werte[k]);
    // Anrechte und Bezugsrechte: keine eigenen Papiere, sondern eine Kennung des Stammpapiers (kennung_von, typ anrecht)
    z.recht = !!(z.p.recht || v.recht);
    z.stamm = z.p.stammpapier || v.stammpapier || null;
    if (z.recht) z.fehlt = [];
  }
  zeilen.sort((a, b) => (!!a.schon - !!b.schon) || (b.fehlt.length > 0) - (a.fehlt.length > 0) || b.p.wartend - a.p.wartend);
  const papiere = zeilen.filter(z => !z.recht), rechte = zeilen.filter(z => z.recht);
  ersetze(koerper, papiere.map(z => zeileEl(z, zaehle)),
    rechte.length ? [el('tr', { class: 'abschnitt' }, el('td', { colspan: '8' }, el('b', null, T.papiere.rechteTitel), ' ', el('span', { class: 'muted klein' }, T.papiere.rechteText))),
      ...rechte.map(z => rechtEl(z, zaehle))] : null);
  status.textContent = T.papiere.bereit(zeilen.filter(z => z.fehlt.length).length);
  folge.hidden = !papiere.some(z => !z.schon && !z.werte.symbol);
  zaehle();

  knopfH.onclick = () => { halt = true; knopfH.disabled = true; };
  // Nach dem Senden: noch offene Fragen vom Server (bei unklarem Ausgang: was nicht mehr offen ist, ist angelegt)
  const nochOffen = async () => new Set((await api('/api/pruefliste/papiere')).papiere.map(p => p.id));
  const markiere = (z, ok, text) => {
    if (ok) { z.fertig = true; z.haken.checked = false; z.haken.disabled = true; ersetze(z.zustand, marke('ok', z.recht ? T.papiere.zugeordnet : T.papiere.angelegt)); }
    else ersetze(z.zustand, marke('fe', T.papiere.fehler), ' ', el('span', { class: 'klein' }, text || ''));
  };
  knopfA.onclick = async () => {
    const auswahl = zeilen.filter(z => z.haken.checked && !z.fertig);
    const anlegen = auswahl.filter(z => !z.recht), kennungen = auswahl.filter(z => z.recht);
    laeuft = true; halt = false; weiterText = false; knopfH.hidden = false; knopfH.disabled = false; zaehle(); ersetze(band);
    let ok = 0, fehler = 0, abbruch = null;
    const senden = async (teil, anfrage, auswerten) => {
      const r = await paketSenden(teil, { senden: async t => auswerten(await anfrage(t)), offene: nochOffen, id: z => z.p.id, erledigt: z => { ok++; markiere(z, true); },
        nochmal: v => { status.textContent = T.papiere.nochmal(v); }, angehalten: () => halt });
      if (r) abbruch = r.stumm ? T.papiere.unterbrochen(ok, auswahl.length) : fehlerText(r.fehler);
    };
    for (let i = 0; i < anlegen.length && !halt && !abbruch; i += PAKET) {
      status.textContent = T.papiere.fortschritt(ok, auswahl.length);
      await senden(anlegen.slice(i, i + PAKET),
        teil => api('/api/pruefliste/papiere', { daten: { papiere: teil.map(z => ({ id: z.p.id, papier: papierAus(z) })) } }),
        r => { for (const e of r.ergebnisse) { const z = anlegen.find(x => x.p.id === e.id); if (!z) continue;
          if (e.ok || e.schon) { ok++; markiere(z, true); } else { fehler++; markiere(z, false, e.fehler && e.fehler.text); } } });
    }
    for (const z of kennungen) {
      if (halt || abbruch) break;
      await senden([z], teil => api(`/api/pruefliste/${teil[0].p.id}`, { daten: { antwort: 'kennung_von', werte: { isin: teil[0].stamm, typ: 'anrecht' } } }),
        () => { ok++; markiere(z, true); });
    }
    laeuft = false; knopfH.hidden = true;
    if (abbruch) { weiterText = true; ersetze(band, fehlerBand(abbruch)); }
    status.textContent = abbruch ? T.papiere.unterbrochen(ok, auswahl.length) : T.papiere.bilanz(T.papiere.ergebnis(ok), fehler) + (halt ? ' ' + T.papiere.angehalten : '');
    zaehle();
    fussNachSchritt(knopfZ, knopfA, { erledigt: zeilen.some(z => z.fertig), waehlbar: zeilen.some(z => !z.fertig && !z.schon), zu: () => dlg.close('ab'), dlg, danach: neuGefragt });
    if (ok) { await neuLaden(); nachlauf(); }
    if (schliessenNach) { dlg.close('ab'); if (ok) toast(T.papiere.fertig(ok)); return; }
    if (ok && !fehler && !abbruch && !zeilen.some(z => !z.fertig && z.haken.checked)) { dlg.close('ok'); toast(T.papiere.fertig(ok)); }
  };
}

function papierAus(z) {
  const w = { ...z.werte, name: z.name.value.trim() || z.werte.name, art: z.art.value || null, waehrung: z.waehrung.value.trim().toUpperCase() || null, land: z.land.value.trim() || null };
  const p = { isin: z.p.isin || undefined };
  for (const [k, v] of Object.entries(w)) if (v) p[k] = v;
  return p;
}

function zeileEl(z, zaehle) {
  const P = T.papiere.sp, w = z.werte, voll = !z.fehlt.length && !z.schon;
  z.haken = el('input', { type: 'checkbox', checked: voll, disabled: !!z.schon, 'aria-label': T.papiere.waehle(w.name || z.p.isin || z.p.wkn) });
  z.name = el('input', { class: 'feld p-name-feld', name: 'name', value: w.name, title: w.name, 'aria-label': T.papiere.sp.name });
  z.art = el('select', { class: 'feld', name: 'art', 'aria-label': T.papiere.sp.art }, el('option', { value: '' }, T.papiere.artFehlt),
    ARTEN.map(a => el('option', { value: a, selected: a === w.art }, a)));
  z.waehrung = el('input', { class: 'feld kurz', name: 'waehrung', value: w.waehrung, list: 'papierWaehrungen', maxlength: 3, placeholder: 'EUR', 'aria-label': T.papiere.sp.waehrung });
  z.land = el('input', { class: 'feld', name: 'land', value: w.land, placeholder: T.papiere.landPlatz, 'aria-label': T.papiere.sp.land });
  z.zustand = el('span', { class: 'zustand' });
  // Name, Art, Währung und Land lassen sich hier ergänzen; wird die Zeile dadurch vollständig, setzt sich der Haken von selbst
  // (außer man hat ihn bewusst entfernt)
  const pruefe = () => {
    const vorher = z.fehlt.length;
    z.werte.name = z.name.value.trim(); z.werte.art = z.art.value; z.werte.waehrung = /^[A-Za-z]{3}$/.test(z.waehrung.value.trim()) ? z.waehrung.value.trim().toUpperCase() : '';
    z.werte.land = z.land.value.trim(); z.name.title = z.werte.name;
    z.fehlt = PFLICHT.filter(k => !z.werte[k]);
    if (vorher && !z.fehlt.length && !z.bewusst && !z.fertig) z.haken.checked = true;
    if (z.fehlt.length) z.haken.checked = false;
    z.haken.disabled = !!z.schon || z.fertig || z.fehlt.length > 0;
    ersetze(fehltEl, fehltText(z)); ersetze(landEl, landText(z)); zeile.classList.toggle('unvollstaendig', z.fehlt.length > 0); zaehle();
  };
  for (const f of [z.name, z.waehrung, z.land]) f.addEventListener('input', pruefe);
  z.art.addEventListener('change', pruefe);
  z.haken.addEventListener('change', () => { z.bewusst = !z.haken.checked; zaehle(); });
  z.haken.disabled = !!z.schon || z.fehlt.length > 0;
  const fehltEl = el('span', { class: 'sub warn-t' }, fehltText(z));
  const landEl = el('span', { class: 'sub muted' }, landText(z));
  const zeile = el('tr', { class: z.fehlt.length ? 'unvollstaendig' : '' },
    el('td', { class: 'wahl' }, z.haken),
    el('td', { class: 'p-name', 'data-sp': P.name }, z.name, fehltEl, z.zustand),
    el('td', { class: 'num', 'data-sp': P.isin }, z.p.isin || '–', z.p.wkn ? el('span', { class: 'sub' }, T.papiere.wkn(z.p.wkn)) : null),
    el('td', { 'data-sp': P.art }, z.art), el('td', { 'data-sp': P.waehrung }, z.waehrung), el('td', { 'data-sp': P.land }, z.land, landEl),
    el('td', { 'data-sp': P.quelle }, T.einst.quelle[w.kursquelle] || w.kursquelle, w.symbol ? el('span', { class: 'sub' }, w.symbol) : null),
    el('td', { class: 'n', 'data-sp': P.belege }, z.p.wartend.toLocaleString('de-DE')));
  return zeile;
}
function fehltText(z) {
  if (z.schon) return T.papiere.schon;
  return z.fehlt.length ? T.papiere.fehlt(z.fehlt.map(k => T.papiere.sp[k]).join(', '), z.grund) : '';
}
const landText = z => z.werte.land ? '' : T.papiere.landFehlt;

// Anrecht oder Bezugsrecht: „gehört zu <Stammpapier>“, sofern es das Stammpapier schon gibt; sonst zuerst die Aktie anlegen
function rechtEl(z, zaehle) {
  const name = z.stamm ? (D.papiere[z.stamm] ? D.papiere[z.stamm].name : z.stamm) : null;
  z.haken = el('input', { type: 'checkbox', checked: !!z.stamm && !z.schon, disabled: !z.stamm || !!z.schon, 'aria-label': T.papiere.gehoertZu(name || '') });
  z.haken.addEventListener('change', () => { z.bewusst = !z.haken.checked; zaehle(); });
  z.zustand = el('span', { class: 'zustand' });
  return el('tr', { class: 'recht' },
    el('td', { class: 'wahl' }, z.haken),
    el('td', { class: 'p-name' }, z.werte.name || z.p.bankname || '–', z.zustand),
    el('td', { class: 'num' }, z.p.isin || '–', z.p.wkn ? el('span', { class: 'sub' }, T.papiere.wkn(z.p.wkn)) : null),
    el('td', { colspan: '4' }, z.stamm ? T.papiere.gehoertZu(name) : el('span', { class: 'warn-t' }, T.papiere.erstStamm)),
    el('td', { class: 'n' }, T.zuo.belege(z.p.wartend)));
}
