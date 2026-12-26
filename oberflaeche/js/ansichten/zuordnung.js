// Alle Fragen zu neuen Depots und Konten auf einer Seite (vor allem beim allerersten Import): je Nummer eine Zeile mit dem, woran
// man sie erkennt (volle Nummer mit hervorgehobenen Endziffern, Belege, Zeitraum, Belegarten) und der Wahl „neues Depot“,
// „gehört zu …“ oder „nicht meins, ignorieren“. Depots werden zuerst übernommen, denn Konten werden Depots zugeordnet.
import { el, ersetze } from '../dom.js';
import { api } from '../api.js';
import { depotListe } from '../daten.js';
import { datum } from '../format.js';
import { T } from '../texte.js';
import { fussNachSchritt, hinweis, knopf, laedtText, marke } from '../ui/bausteine.js';
import { sammelFenster } from '../ui/sammel.js';
import { fehlerBand, ladeFehler } from '../ui/felder.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { neuLaden } from './aktionen.js';
import { klaerung } from './fragebild.js';
import { nachlauf, neuGefragt } from './pruefung.js';

// Nummer wie auf dem Beleg in Gruppen, die Endziffern hervorgehoben; „Beträge verbergen“ blendet den vorderen Teil aus
export function nummerEl(voll, kurz) {
  const z = String(voll || '').replace(/\D/g, '');
  if (z.length < 4) return el('span', { class: 'nr' }, kurz || voll || '–');
  const ende = z.slice(-2), rest = z.slice(0, -2), mitte = rest.slice(-7), vorne = rest.slice(0, -7);
  return el('span', { class: 'nr' }, el('span', { class: 'nr-vorne' }, [vorne, mitte].filter(Boolean).join(' ') + ' '), el('b', { class: 'nr-ende' }, ende));
}

// Schlägt der Server mehreren neuen Depots denselben Namen vor, heißen sie nach ihren Endziffern („Depot …01“)
export function namenEindeutig(fragen) {
  const neu = fragen.filter(f => f.unterart === 'neues_depot' && f.vorschlag && f.vorschlag.name);
  return fragen.map(f => neu.includes(f) && neu.some(x => x !== f && x.vorschlag.name === f.vorschlag.name)
    ? { ...f, vorschlag: { ...f.vorschlag, name: T.zuo.art.neues_depot + ' ' + (f.nummer || '…' + String(f.nummer_voll).replace(/\D/g, '').slice(-2)) } } : f);
}

// Werte einer Zeile: 'neu' (neues Depot), 'zu:<depot-id>' (vorhandenes Depot), 'zu:neu:<zeile>' (das Depot, das eine andere
// Zeile erst anlegt; nur Zeilen mit „neues Depot“, nie sich selbst – so entstehen weder Ketten noch Kreise), 'ignorieren',
// 'spaeter' (Frage bleibt offen) oder '' (noch zu wählen).
export async function zuordnungDialog() {
  const band = el('div', { class: 'band-platz' });
  const koerper = el('div', { class: 'zuo-zeilen' }, laedtText());
  const knopfU = knopf(T.zuo.knopf(0), { disabled: true, 'data-schreibt': '' }, 'haupt');
  const zahl = el('span', { class: 'sammel-zahl' });
  const knopfZ = knopf(T.akt.abbrechen, { onclick: () => { if (laeuft) ersetze(band, hinweis('', 'ca', T.sammel.laeuft, T.zuo.laeuftNoch)); else dlg.close('ab'); } }, 'leise');
  const { dlg } = sammelFenster({ titel: T.zuo.sammelTitel, text: T.zuo.text, inhalt: [koerper, band], zahl, knoepfe: [knopfZ, knopfU], klasse: '' });
  let laeuft = false;   // mitten im Übernehmen nicht still schließen: was schon übernommen ist, bleibt ohnehin
  dlg.oncancel = e => { if (laeuft) { e.preventDefault(); ersetze(band, hinweis('', 'ca', T.sammel.laeuft, T.zuo.laeuftNoch)); } };
  let fragen, depots;
  try { [fragen, depots] = await Promise.all([api('/api/pruefliste/zuordnungen').then(r => r.zuordnungen), depotListe()]); }
  catch (e) { ersetze(koerper); ersetze(band, ladeFehler(T.laden.fragen, e, () => { dlg.close('wechsel'); zuordnungDialog(); })); return; }
  for (const f of fragen) f.nummer = f.nummer || (f.nummer_voll ? '…' + String(f.nummer_voll).replace(/\D/g, '').slice(-2) : '');   // gekürzt für Texte
  fragen = namenEindeutig(fragen);
  const zeilen = fragen.map(f => zeile(f, depots, () => zeilen, () => alleNeu()));
  const zaehle = () => { const n = zeilen.filter(z => !z.fertig && !['', 'spaeter'].includes(z.wert())).length; zahl.textContent = T.sammel.ausgewaehlt(n); if (!weiter) knopfU.textContent = T.zuo.knopf(n, zeilen.filter(z => !z.fertig && z.wert() === 'neu').length); };
  let weiter = false;
  const alleNeu = () => { for (const z of zeilen) z.optionen(); zaehle(); };
  alleNeu();
  ersetze(koerper, zeilen.map(z => z.knoten));
  koerper.addEventListener('change', () => { if (!laeuft) ersetze(band); });   // ein überholter Hinweis („noch zu wählen“) verschwindet
  knopfU.disabled = !zeilen.length;

  // Rückfrage im Fenster (gleiche Namen): löst mit true/false auf
  const gleich = (name, a, b) => new Promise(r => {
    const wahl = ja => () => { ersetze(band); r(ja); }, nummer = z => ({ feld: 'nummer', typ: 'text', bezeichnung: T.zuo.art[z.f.unterart], wert: z.f.nummer });
    ersetze(band, klaerung({ titel: T.zuo.gleicherName, satz: T.zuo.gleicherSatz(name), quelle: { art: 'eingabe', dokumente: [], angaben: [nummer(a), nummer(b)] }, eintrag: { eintraege: [], weitere: 0 },
      antworten: [{ id: 'eins', name: T.zuo.zusammenlegen(name), tun: wahl(true) }, { id: 'zwei', name: T.zuo.getrennt(name), tun: wahl(false) }] }));
    band.scrollIntoView({ block: 'nearest' }); band.querySelector('.knopf').focus({ preventScroll: true });
  });

  knopfU.onclick = async () => {
    ersetze(band);
    const offen = zeilen.filter(z => !z.fertig && z.wert() === '');
    if (offen.length) { ersetze(band, fehlerBand(T.zuo.nochWaehlen(offen.map(z => T.zuo.art[z.f.unterart] + ' ' + z.f.nummer).join(', ')))); return; }
    // zwei neue Depots mit gleichem Namen: zusammenlegen gemeint?
    const neue = zeilen.filter(z => !z.fertig && z.wert() === 'neu' && z.name.value.trim());
    for (const z of neue) {
      const erster = neue.find(x => x !== z && x.name.value.trim().toLowerCase() === z.name.value.trim().toLowerCase() && neue.indexOf(x) < neue.indexOf(z));
      if (erster && z.wert() === 'neu' && await gleich(z.name.value.trim(), erster, z)) { z.setze('zu:neu:' + erster.f.id); alleNeu(); }
    }
    knopfU.disabled = true; laeuft = true;
    let ok = 0, abbruch = false;
    const neuIds = {};
    // Reihenfolge: erst neue Depots, dann Depotnummern dazu, dann Konten; „später“ bleibt offen
    const reihe = [...zeilen.filter(z => z.f.unterart === 'neues_depot' && z.wert() === 'neu'),
      ...zeilen.filter(z => z.f.unterart === 'neues_depot' && z.wert() !== 'neu'), ...zeilen.filter(z => z.f.unterart !== 'neues_depot')];
    for (const z of reihe) {
      const w = z.wert();
      if (z.fertig || w === 'spaeter') continue;
      let antwort, werte = {};
      if (w === 'neu') { antwort = 'depot_neu'; if (z.name.value.trim()) werte = { name: z.name.value.trim() }; }
      else if (w === 'ignorieren') antwort = 'ignorieren';
      else {
        antwort = 'depot_zu';
        const ziel = w.startsWith('zu:neu:') ? neuIds[w.slice(7)] : w.slice(3);
        if (!ziel) {   // das Depot der anderen Zeile ist nicht angelegt: nichts senden, sagen warum
          const quelle = zeilen.find(x => String(x.f.id) === w.slice(7));
          ersetze(z.zustand, marke('fe', T.zuo.fehler), ' ', el('span', { class: 'klein' }, T.zuo.erstAnlegen(quelle ? quelle.name.value.trim() || quelle.f.nummer : '')));
          continue;
        }
        werte = { depot: ziel };
      }
      // bis zu drei Versuche; bei unklarem Ausgang (Proxy-Abbruch, Verbindung weg) nachsehen, ob die Frage noch offen ist
      let erledigt = false, fehler = null, selbst = false;
      for (let versuch = 1; !erledigt && !fehler; versuch++) {
        try { await api(`/api/pruefliste/${z.f.id}`, { daten: { antwort, werte, grund: T.zuo.titel } }); erledigt = true; }
        catch (e) {
          if (e.grund === 'schon_beantwortet') { erledigt = selbst = true; break; }   // die Belege haben sie inzwischen beantwortet
          if (!e.unklar && e.status !== 0) { fehler = fehlerText(e); break; }
          try { if (!(await api('/api/pruefliste/zuordnungen')).zuordnungen.some(x => x.id === z.f.id)) { erledigt = true; break; } } catch (e2) { /* weiter versuchen */ }
          if (versuch >= 3) { fehler = T.zuo.unterbrochen; abbruch = true; break; }
          await new Promise(r => setTimeout(r, versuch * 2000));
        }
      }
      if (erledigt) {
        if (antwort === 'depot_neu') {   // die neue Kennung steht danach in den Zuordnungen bei dieser Nummer
          const zu = (await api('/api/einlesen/zuordnungen')).zuordnungen.find(x => x.art === 'depot' && x.nummer_voll === z.f.nummer_voll);
          if (zu) neuIds[String(z.f.id)] = zu.ziel;
        }
        z.fertig = true; ok++; ersetze(z.zustand, marke('ok', selbst ? T.belege.selbst.marke : T.zuo.uebernommen));
      } else ersetze(z.zustand, marke('fe', T.zuo.fehler), ' ', el('span', { class: 'klein' }, fehler));
      if (abbruch) break;
    }
    laeuft = false; weiter = abbruch; zaehle();
    if (ok) { await neuLaden(); nachlauf(); }
    if (abbruch) { ersetze(band, fehlerBand(T.zuo.unterbrochen)); knopfU.textContent = T.papiere.weiter; }
    if (zeilen.every(z => z.fertig || z.wert() === 'spaeter')) { dlg.close('ok'); toast(T.zuo.fertig(ok)); } else knopfU.disabled = false;
    fussNachSchritt(knopfZ, knopfU, { erledigt: zeilen.some(z => z.fertig), waehlbar: zeilen.some(z => !z.fertig), zu: () => dlg.close('ab'), dlg, danach: neuGefragt });
  };
}

function zeile(f, depots, alle, alleNeu) {
  const konto = f.unterart === 'neues_konto';
  const vor = f.vorschlag || {};
  const name = el('input', { class: 'feld', name: 'name-' + f.id, value: konto ? '' : (vor.name || ''), placeholder: T.zuo.namePlatz, 'aria-label': T.pruef.depot.name });
  const wahl = el('select', { class: 'feld', name: 'wahl-' + f.id, 'aria-label': T.zuo.wahlAria(T.zuo.art[f.unterart], f.nummer) });
  const hinweis = el('span', { class: 'sub warn-t' });
  let bewusst = false, wert = null, verloren = '';
  // Vorschlag: Depot laut Server; bei Konten das Depot, das auf ihren Belegen meist steht – ist das eine Zeile hier, deren Ziel
  // (mitgezogen, solange der Nutzer nichts selbst wählt); ohne eindeutigen Vorschlag nichts vorwählen
  const vorschlag = () => {
    if (vor.antwort === 'depot_zu' && vor.depot) return 'zu:' + vor.depot;
    if (!konto) return 'neu';
    const z = vor.depot_nummer_voll && alle().find(x => x.f.unterart === 'neues_depot' && x.f.nummer_voll === vor.depot_nummer_voll);
    if (!z) return '';
    const w = z.wert();
    return w === 'neu' ? 'zu:neu:' + z.f.id : w.startsWith('zu:') ? w : '';
  };
  const label = z => z.name.value.trim() || T.zuo.art.neues_depot + ' ' + z.f.nummer;
  const optionen = () => {
    const neue = alle().filter(z => z !== self && z.f.unterart === 'neues_depot' && z.wert() === 'neu');
    const zu = [...depots.map(d => el('option', { value: 'zu:' + d.id }, T.zuo.zu(d.name || d.id))),
      ...neue.map(z => el('option', { value: 'zu:neu:' + z.f.id }, T.zuo.zuNeu(label(z))))];
    const neu = el('option', { value: 'neu' }, konto ? T.zuo.neuFuerKonto : T.zuo.neu);
    const rest = [el('option', { value: 'ignorieren' }, T.zuo.ignorieren), el('option', { value: 'spaeter' }, T.zuo.spaeter)];
    const leer = el('option', { value: '' }, T.zuo.bitteWaehlen);
    const vorher = wert;
    if (!bewusst) wert = vorschlag();
    // die gewählte (oder vorgeschlagene) Zeile ist kein neues Depot mehr: sichtbar sagen, nicht still umstellen
    const weg = [vorher, wert].find(v => v && v.startsWith('zu:neu:') && !neue.some(z => 'zu:neu:' + z.f.id === v));
    if (weg && (!wert || wert === weg)) { const z = alle().find(x => 'zu:neu:' + x.f.id === weg); verloren = z ? label(z) : ''; wert = ''; }
    else if (wert) verloren = '';
    ersetze(wahl, ...(konto ? [leer, ...zu, neu, ...rest] : [neu, ...zu, ...rest, leer]));
    wahl.value = wert || '';
    if (wahl.value !== (wert || '')) wahl.value = '';
    name.hidden = wahl.value !== 'neu';
    hinweis.textContent = verloren && !wert ? T.zuo.zielWeg(verloren) : '';
  };
  wahl.addEventListener('change', () => { bewusst = true; wert = wahl.value; verloren = ''; alleNeu(); });
  name.addEventListener('input', () => alleNeu());
  const zustand = el('span', { class: 'zustand' });
  const arten = (f.belegarten || []).map(a => T.belege.belegart[a] || a);
  const artText = arten.length > 3 ? T.zuo.undWeitere(arten.slice(0, 3).join(', ')) : arten.join(', ');
  const kennt = [T.zuo.belege(f.belege), f.von ? T.zuo.zeitraum(datum(f.von), datum(f.bis)) : null, artText || null].filter(Boolean).join(', ');
  const knoten = el('div', { class: 'zuo-zeile' + (konto ? ' konto' : '') },
    el('div', { class: 'zuo-nr' }, el('span', { class: 'muted klein' }, T.zuo.art[f.unterart]), ' ', nummerEl(f.nummer_voll, f.nummer), el('span', { class: 'sub' }, kennt),
      vor.depot_nummer ? el('span', { class: 'sub' }, T.zuo.aufBelegen(vor.depot_nummer)) : null),
    el('div', { class: 'zuo-wahl' }, wahl, name, hinweis, zustand));
  const self = { f, knoten, name, zustand, optionen, fertig: false,
    wert: () => wert === null ? '' : wert,
    setze: v => { wert = v; bewusst = true; } };
  wert = konto ? null : vorschlag();
  return self;
}
