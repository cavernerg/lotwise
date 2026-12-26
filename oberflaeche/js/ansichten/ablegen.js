// Nicht erkannte Schreiben gesammelt ablegen (POST /api/pruefliste/ablegen): je Datei eine Zeile mit Dateiname, Tag, Seitenzahl und dem
// Weg zum Beleg; „Hier zeigen“ klappt die erste Seite auf. Nichts ist vorausgewählt; der Nutzer setzt die Haken („Alle auswählen“).
// Abgelegtes bleibt unter „Alle Belege“ und „Erledigt“ und lässt sich dort wieder öffnen. Abbruch am Proxy wie bei den Splits.
import { el, ersetze } from '../dom.js';
import { api } from '../api.js';
import { liste } from '../daten.js';
import { VERBORGEN, datum } from '../format.js';
import { T } from '../texte.js';
import { fussNachSchritt, knopf, marke } from '../ui/bausteine.js';
import { alleHaken, auswahlStand, sammelFenster, schliessenFragen } from '../ui/sammel.js';
import { belegWeg, seitenBild } from '../ui/beleg.js';
import { fehlerBand, ladeFehler } from '../ui/felder.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { kurzEl } from './fragebild.js';
import { neuLaden } from './aktionen.js';
import { paketSenden } from './paket.js';
import { nachlauf } from './pruefung.js';

const PAKET = 100;
export const ablegbar = p => p.status !== 'erledigt' && p.art === 'unbekanntes_layout' && p.unterart === 'unbekannt' && (p.antworten || []).includes('ablegen');
const offeneIds = async () => new Set((await api('/api/pruefliste')).pruefpunkte.filter(ablegbar).map(p => p.id));

export async function ablegenDialog(wiederOeffnen) {
  const status = el('p', { class: 'muted klein', role: 'status', 'aria-live': 'polite' }, T.allg.laedt);
  const koerper = el('tbody');
  const band = el('div', { class: 'band-platz' });
  const knopfA = knopf(T.ablegen.knopf(0), { disabled: true, 'data-schreibt': '' }, 'haupt');
  const zahl = el('span', { class: 'sammel-zahl', role: 'status' }, T.sammel.ausgewaehlt(0));
  const knopfZ = knopf(T.akt.abbrechen, { onclick: () => schliessen() }, 'leise');
  let laeuft = false, halt = false, schliessenNach = false, weiter = false, zeilen = [];
  const alle = alleHaken(() => zeilen.filter(z => !z.fertig).map(z => z.haken), an => { for (const z of zeilen) if (!z.fertig) z.haken.checked = an; zaehle(); });
  const { dlg } = sammelFenster({ titel: T.ablegen.titel, text: T.ablegen.text, stand: status, alle: alle.knoten, zahl, knoepfe: [knopfZ, knopfA], inhalt: [
    el('div', { class: 'tab-scroll' }, el('table', { class: 't papiere ablegen' }, el('thead', null, el('tr', null,
      el('th', { class: 'wahl' }, T.ablegen.sp.ablegen), el('th', null, T.ablegen.sp.datei), el('th', null, T.ablegen.sp.tag), el('th', { class: 'n', 'data-seiten': '', hidden: true }, T.ablegen.sp.seiten), el('th', null, el('span', { class: 'vh' }, T.beleg.ansehen)))), koerper)),
    band] });
  const schliessen = schliessenFragen(dlg, band, T.ablegen.schliessenFrage, () => laeuft, () => { halt = true; schliessenNach = true; });

  let ps;
  try { ps = (await api('/api/pruefliste')).pruefpunkte.filter(ablegbar); }
  catch (e) { ersetze(band, ladeFehler(T.laden.belege, e, () => { dlg.close('wechsel'); ablegenDialog(wiederOeffnen); })); return; }
  zeilen = ps.map(p => {
    const dok = ((p.quelle && p.quelle.dokumente) || []).find(d => d.id === p.dokument_id), datei = (dok && dok.dateiname) || T.belege.belegNr(p.dokument_id || p.id);
    const seiten = el('span', null, p.dokument_id ? '…' : '–'), tag = el('span', null, p.dokument_id ? '…' : '–');
    const vorschau = el('tr', { class: 'vorschau-z', hidden: true });
    const z = { p, datei, seiten, tag, vorschau, haken: el('input', { type: 'checkbox', 'aria-label': T.ablegen.waehle(datei) }), zustand: el('span', { class: 'zustand' }) };
    const ansehen = knopf(T.ablegen.ansehen, { class: 'knopf leise mini', 'aria-expanded': 'false', onclick: () => {
      const auf = vorschau.hidden;
      if (auf && !vorschau.firstChild) {
        const bild = VERBORGEN.an ? null : el('img', { class: 'ablegen-bild', alt: T.ablegen.bildAlt(datei), onerror: e => e.target.replaceWith(el('p', { class: 'muted klein' }, T.pruef.keinBild)) });
        ersetze(vorschau, el('td', { colspan: '5' }, bild || el('p', { class: 'muted klein' }, T.pruef.bildVerborgen)));
        if (bild) seitenBild(bild, `/api/dokumente/${p.dokument_id}/seite/1.png`);
      }
      vorschau.hidden = !auf; ansehen.setAttribute('aria-expanded', String(auf)); ansehen.textContent = auf ? T.ablegen.zuklappen : T.ablegen.ansehen;
    } });
    z.zeile = el('tr', null, el('td', { class: 'wahl' }, z.haken), el('td', { class: 'p-name' }, datei, z.zustand), el('td', { 'data-sp': T.ablegen.sp.tag }, tag), el('td', { class: 'n', 'data-sp': T.ablegen.sp.seiten, 'data-seiten': '', hidden: !koerper.querySelector('[data-seiten]:not([hidden])') }, seiten),
      el('td', { class: 'ablegen-weg' }, p.dokument_id ? [ansehen, ' ', belegWeg(p.dokument_id, { von: datei, text: T.ablegen.imTab, class: 'knopf leise mini' })] : null));
    return z;
  });
  ersetze(koerper, zeilen.map(z => [z.zeile, z.vorschau]).flat());
  // Tag und Seitenzahl je Beleg, höchstens sechs Anfragen zugleich
  const schlange = zeilen.filter(z => z.p.dokument_id);
  const holen = async () => { for (let z; (z = schlange.shift());) {
    try { const d = (await liste(`/api/dokumente/${z.p.dokument_id}`)).dokument; z.tag.textContent = d.belegdatum ? datum(d.belegdatum) : d.eingang ? T.ablegen.hochgeladen(datum(String(d.eingang).slice(0, 10))) : '–'; z.seiten.textContent = d.seiten ? String(d.seiten) : '–'; if (d.seiten) koerper.closest('table').querySelectorAll('[data-seiten]').forEach(x => { x.hidden = false; }); }
    catch (e) { z.seiten.textContent = z.tag.textContent = '–'; } } };
  for (let i = 0; i < 6; i++) holen();
  function zaehle() { const n = zeilen.filter(z => z.haken.checked && !z.fertig).length; auswahlStand(zahl, knopfA, n, laeuft); alle.stand(); knopfA.textContent = weiter ? T.papiere.weiter : T.ablegen.knopf(n); }
  for (const z of zeilen) z.haken.addEventListener('change', zaehle);
  status.textContent = '';
  zaehle();

  const markiere = (z, ok, text) => {
    if (ok) { z.fertig = true; z.haken.checked = false; z.haken.disabled = true; ersetze(z.zustand, ' ', marke('ok', T.ablegen.abgelegt)); }
    else ersetze(z.zustand, ' ', marke('fe', T.papiere.fehler), ' ', el('span', { class: 'klein' }, text || ''));
  };
  knopfA.onclick = async () => {
    const auswahl = zeilen.filter(z => z.haken.checked && !z.fertig), erledigt = [];
    laeuft = true; halt = false; weiter = false; zaehle(); ersetze(band);
    let fehler = 0, abbruch = null;
    for (let i = 0; i < auswahl.length && !halt && !abbruch; i += PAKET) {
      status.textContent = T.ablegen.fortschritt(erledigt.length, auswahl.length);
      const r = await paketSenden(auswahl.slice(i, i + PAKET), {
        senden: async teil => {
          for (const e of (await api('/api/pruefliste/ablegen', { daten: { ids: teil.map(z => z.p.id) } })).ergebnisse) { const z = teil.find(x => x.p.id === e.id); if (!z) continue;
            if (e.ok) { erledigt.push(z.p.id); markiere(z, true); } else { fehler++; markiere(z, false, e.fehler && e.fehler.text); } }
        },
        offene: offeneIds, id: z => z.p.id, erledigt: z => { erledigt.push(z.p.id); markiere(z, true); },
        nochmal: v => { status.textContent = T.papiere.nochmal(v); }, angehalten: () => halt });
      if (r) abbruch = r.stumm ? T.ablegen.unterbrochen(erledigt.length, auswahl.length) : fehlerText(r.fehler);
    }
    laeuft = false;
    if (abbruch) { weiter = true; ersetze(band, fehlerBand(abbruch)); }
    status.textContent = abbruch ? T.ablegen.unterbrochen(erledigt.length, auswahl.length) : T.ablegen.ergebnis(erledigt.length, fehler);
    zaehle();
    zahl.hidden = !zeilen.some(z => !z.fertig);
    fussNachSchritt(knopfZ, knopfA, { erledigt: zeilen.some(z => z.fertig), waehlbar: zeilen.some(z => !z.fertig), zu: () => dlg.close('ab'), dlg, danach: neuLaden });
    const fertig = () => toast(T.ablegen.fertig(erledigt.length), () => wiederOeffnen(erledigt.slice()));
    if (erledigt.length) { await neuLaden(); nachlauf(); }
    if (schliessenNach) { dlg.close('ab'); if (erledigt.length) fertig(); return; }
    if (erledigt.length && !fehler && !abbruch) { dlg.close('ok'); fertig(); }
  };
}
