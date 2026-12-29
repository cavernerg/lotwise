// Mein Konto (Passwort, Sitzungen, SSO verknüpfen, abmelden) und für Verwalter „Konten“ (Routen in api_formate.md 15).
import { el, ersetze } from '../dom.js';
import { abschied, api, sende } from '../api.js';
import { zeitpunkt } from '../format.js';
import { seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { schmal } from '../ui/breite.js';
import { abschnitt, hinweis, kachelFlaeche, knopf, laedtBaender, mehrKnopf } from '../ui/bausteine.js';
import { erklAn } from '../ui/erklaerung.js';
import { ladeFehler, textFeld } from '../ui/felder.js';
import { toast } from '../ui/meldung.js';
import { schalter } from '../ui/schalter.js';
import { feldFehler, leerPruefen, mitHilfe } from '../ui/maske.js';
import { formDialog, rueckfrage, zurueckholen } from './aktionen.js';
import { satz } from './kurse_tag.js';
import { senden, sendeKnopf } from '../ui/senden.js';
import { zeilenMenue } from '../ui/menue.js';
import { BAND, kopf } from '../ui/rahmen.js';

const MIN = 12;
// Gerät aus der Kennung des Browsers, kurz: „Chrome unter Windows“
function geraet(ua) {
  if (!ua) return T.konto.unbekanntesGeraet;
  const b = /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : null;
  const s = /iPhone|iPad/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Windows/.test(ua) ? 'Windows' : /Mac OS/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : null;
  return b && s ? T.konto.geraetText(b, s) : b || s || ua.slice(0, 40);
}
export const pwFeld = (name, label, auto) => textFeld(name, label, { type: 'password', autocomplete: auto, minlength: String(MIN) });
// Neues Passwort (und seine Wiederholung) vor dem Senden: Einträge für pruefen(fd) von formDialog
function pwPruefen(fd, mitWiederholung) {
  const a = String(fd.get('neu') || ''), b = String(fd.get('wdh') || ''), l = [];
  if (a.length < MIN) l.push({ feld: 'neu', satz: a ? T.konto.zuKurz(MIN) : T.konto.pwNeuFehlt, falsch: !!a });
  if (mitWiederholung && !b) l.push({ feld: 'wdh', satz: T.konto.pwWdhFehlt });
  else if (mitWiederholung && a.length >= MIN && a !== b) l.push({ feld: 'wdh', satz: T.konto.ungleich, falsch: true });
  return l;
}

export function meinKonto(box) {
  const inhalt = el('div', { class: 'es-inhalt' }, laedtBaender());
  ersetze(box, kopf(T.seiten.konto), inhalt);
  laden(inhalt).catch(e => ersetze(inhalt, e.status === 404 || e.status === 400 ? abschnitt('h-leer', T.konto.keinKontoTitel, null, satz(T.konto.keinKonto)) : ladeFehler(T.laden.konto, e, () => meinKonto(box))));
}
async function laden(box) {
  const [d, zustand] = await Promise.all([api('/api/konto'), api('/api/anmeldung/zustand').catch(() => ({}))]);
  const { konto, sitzungen, lokal_aus } = d, verkn = d.verknuepfungen || [], sso = zustand.sso;
  const neuZeichnen = () => laden(box).catch(e => ersetze(box, ladeFehler(T.laden.konto, e, neuZeichnen)));
  const angaben = [[T.konto.name, konto.name], [T.konto.sp.rolle, konto.verwalter ? T.konto.verwalter : T.konto.nutzer], [T.konto.angelegt, zeitpunkt(konto.angelegt)], [T.konto.zuletzt, zeitpunkt(konto.zuletzt)],
    [T.konto.anmeldung, ([konto.lokal && !lokal_aus ? T.konto.passwort : null, verkn.length ? (sso ? sso.name : T.konto.sso) : null].filter(Boolean).join(', ') || '–')]];
  ersetze(box,
    hinweiseTafel(d.hinweise || [], neuZeichnen, false),
    abschnitt('h-anmeldung', T.konto.anmeldungTitel, null,
      el('dl', { class: 'dl2 mk-angaben' }, angaben.map(([t, d]) => el('div', null, el('dt', null, t), el('dd', null, d)))),
      verkn.length ? el('ul', { class: 'bn-liste' }, verkn.map(v => el('li', null, el('span', { class: 'bn-text' }, el('b', null, T.konto.sso), el('span', { class: 'es-zusatz' }, sso ? sso.name + ', ' : null, T.konto.verknuepftSeit(v.anbieter, zeitpunkt(v.angelegt)))),
        knopf(T.konto.ssoLoesen + ' …', { class: 'knopf leise mini', 'data-schreibt': '', onclick: () => loesenDialog(v, konto.lokal) })))) : null,
      el('div', { class: 'knopfreihe' }, knopf(konto.lokal ? T.konto.pwAendern : T.konto.pwSetzenEigen, { onclick: () => passwortDialog(konto.lokal), 'data-schreibt': '' }),
        !verkn.length && sso ? erklAn(knopf(T.konto.ssoVerknuepfen(sso.name), { 'data-schreibt': '', onclick: () => verbindenDialog(sso.name, konto.lokal) }), T.konto.ssoMoeglich(sso.name)) : null,
        erklAn(sendeKnopf(T.konto.abmelden, T.wartet.abmelden, abmelden, { 'data-schreibt': null }), T.konto.abmeldenText))),
    abschnitt('h-geraete', T.konto.sitzungen, null, el('table', { class: 't schmal geraete', 'aria-labelledby': 'h-geraete' },
      el('thead', null, el('tr', null, el('th', { scope: 'col' }, T.konto.geraetSp), el('th', { scope: 'col', class: 'nb' }, T.konto.anmeldung), el('th', { scope: 'col' }, T.konto.sp.zuletzt), el('th', { scope: 'col' }, el('span', { class: 'vh' }, T.konto.sp.aktion)))),
      el('tbody', null, sitzungen.map(s => el('tr', null, el('th', { scope: 'row' }, geraet(s.geraet), s.aktuell ? el('span', { class: 'sub' }, T.konto.dieses) : null),
        el('td', { class: 'nb' }, T.konto.art[s.art] || s.art, el('span', { class: 'sub' }, T.konto.seit(zeitpunkt(s.angelegt)))), el('td', null, schmal() ? T.konto.zuletztAm(zeitpunkt(s.zuletzt)) : zeitpunkt(s.zuletzt)),
        el('td', { class: 'n' }, s.aktuell ? null : knopf(T.konto.beenden + ' …', { class: 'knopf leise mini', 'aria-label': T.konto.beendenZu(geraet(s.geraet)), 'data-schreibt': '', onclick: () => geraetAbmelden(s, neuZeichnen) })))))),
      sitzungen.length > 1 ? el('div', { class: 'knopfreihe' }, knopf(T.konto.andereAbmelden + ' …', { 'data-schreibt': '', onclick: () => andereAbmelden(sitzungen.filter(s => !s.aktuell), neuZeichnen) })) : null),
    verlaufTafel(d.verlauf || []),
    konto.verwalter ? kachelFlaeche('nav', { class: 'nur-liste', 'aria-label': T.seiten.konten }, el('ul', { class: 'es-liste' }, el('li', null, el('a', { href: seitenLink('konten') }, T.konto.zuKonten, el('span', { 'aria-hidden': 'true' }, '›'))))) : null);
}
// Spur der Zugangsänderungen (neueste zuerst): die letzten 5 offen, der Rest aufklappbar; „durch Verwalter“ hervorgehoben
function verlaufTafel(l) {
  if (!l.length) return null;
  const z = v => el('li', { class: v.durch === 'verwalter' ? 'durch-verwalter' : null }, el('span', { class: 'bn-text' }, el('b', null, T.konto.verlaufArt[v.art] || v.art), ' ',
    v.durch === 'verwalter' ? el('mark', null, T.konto.durch.verwalter) : el('span', { class: 'muted' }, T.konto.durch[v.durch] || v.durch)), el('span', { class: 'muted' }, zeitpunkt(v.zeit)));
  const liste = el('ul', { class: 'bn-liste' }), fuss = el('div');
  const zeige = alle => {
    ersetze(liste, (alle ? l : l.slice(0, 5)).map(z));
    fuss.hidden = l.length <= 5;
    ersetze(fuss, l.length > 5 ? mehrKnopf(alle, T.zeigen.aeltere(l.length - 5), () => { zeige(true); fuss.firstChild.focus(); }, () => { zeige(false); fuss.firstChild.focus(); }) : null);
  };
  zeige(false);
  return abschnitt('h-verlauf', T.konto.verlaufTitel, T.konto.verlaufUnter, liste, fuss);
}
// Hinweise an den Kontoinhaber (SSO neu verknüpft, Passwort zurückgesetzt): was geschah und was zu tun ist, wenn man es nicht war
export function hinweiseTafel(hinweise, danach, mitLink = true) {
  if (!hinweise.length) return null;
  return hinweis('konto-hinweis', 'of', T.konto.hinweisTitel,
    hinweise.map(h => el('p', null, el('b', null, (T.konto.hinweis[h.art] || T.konto.hinweis.anders)(zeitpunkt(h.zeit))), ' ', T.konto.hinweisTun[h.art] || T.konto.hinweisTun.anders)),
    [sendeKnopf(T.konto.hinweiseGelesen, T.wartet.speichern, async () => {
      await sende('/api/konto/hinweise', undefined, 'DELETE'); BAND.zusatz = null; return { text: T.konto.hinweiseBestaetigt, danach }; }),
      mitLink ? el('a', { href: seitenLink('konto') }, T.konto.zuMeinemKonto) : null].filter(Boolean), { role: 'alert' });
}
// neu=1: die Anmeldeseite schickt einen noch Angemeldeten sonst gleich wieder zurück
const neuAnmelden = (seite, arg) => el('a', { class: 'knopf', href: '/anmeldung/?neu=1&ziel=' + encodeURIComponent('/' + seitenLink(seite, arg)) }, T.konto.neuAnmelden);
// SSO verbinden, erstes Passwort: mit Passwort (falls das Konto eines hat); ohne nur kurz nach der SSO-Anmeldung (frische_anmeldung)
export const pwNoetig = { pruefen: fd => leerPruefen(fd, 'passwort', T.konto.pwFehlt) };
function verbindenDialog(name, mitPasswort) {
  const d = formDialog({ titel: T.konto.ssoVerknuepfen(name), inhalt: [T.konto.verbindenText(name).map(x => el('p', null, x)), mitPasswort ? pwFeld('passwort', T.konto.pwBestaetigen, 'current-password') : null],
    speichernText: T.konto.weiterZu(name), wartet: T.wartet.weiterleiten, ...(mitPasswort ? pwNoetig : {}),
    speichern: async fd => {
      try {
        const r = await sende('/api/anmeldung/oidc/start', { verknuepfen: true, ziel: '/' + seitenLink('konto'), ...(mitPasswort ? { passwort: fd.get('passwort') } : {}) });
        location.assign(r.weiter);
        return false;
      } catch (e) { throw frisch(e, d, mitPasswort && 'passwort'); }
    } });
}
// Fehler eines Fensters, das das Passwort verlangt: falsch → Satz an diesem Feld; zu lange her → „Neu anmelden“ steht daneben
export function frisch(e, d, feld, seite = 'konto', arg = '') {
  if (feld && e.code === 'anmeldung') return feldFehler({ [feld]: T.konto.pwAltFalsch });
  if (e.grund === 'frische_anmeldung') { e.code = 'x'; e.text = T.meldung.konflikt.frische_anmeldung; setTimeout(() => d.band.append(neuAnmelden(seite, arg))); }
  return e;
}
function loesenDialog(v, mitPasswort) {
  const d = rueckfrage({ frage: T.konto.loesenTitel, gegenstand: v.anbieter, folge: T.konto.loesenText, zurueck: T.konto.loesenZurueck, bleibt: T.konto.loesenBleibt,
    mehr: mitPasswort ? pwFeld('passwort', T.konto.pwBestaetigen, 'current-password') : null, tat: T.konto.ssoLoesen, wartet: T.wartet.loesen, ...(mitPasswort ? pwNoetig : {}),
    tun: async fd => {
      try { await api('/api/konto/sso/' + v.id, { methode: 'DELETE', daten: mitPasswort ? { passwort: fd.get('passwort') } : {} }); }
      catch (e) { throw frisch(e, d, mitPasswort && 'passwort'); }
      return T.konto.ssoGeloest;
    } });
}
// Eine beendete Anmeldung kommt nicht zurück: Auf dem Gerät ist sie neu nötig
function geraetAbmelden(s, danach) {
  rueckfrage({ frage: T.konto.beendenTitel, gegenstand: T.konto.beendenGegenstand(geraet(s.geraet), zeitpunkt(s.zuletzt)), folge: T.konto.beendenFolge, zurueck: T.konto.beendenZurueck, tat: T.konto.beendenKnopf, wartet: T.wartet.abmelden,
    neu: false, nachher: danach, tun: async () => { await api('/api/konto/sitzungen/' + s.id, { methode: 'DELETE' }); return T.konto.geraetAbgemeldet; } });
}
function andereAbmelden(l, danach) {
  rueckfrage({ frage: T.konto.andereTitel, gegenstand: T.konto.andereGegenstand(l.map(s => geraet(s.geraet))), folge: T.konto.andereFolge, zurueck: T.konto.andereZurueck, bleibt: T.konto.andereBleibt, tat: T.konto.andereKnopf, wartet: T.wartet.abmelden,
    neu: false, nachher: danach, tun: async () => { await api('/api/konto/sitzungen', { methode: 'DELETE' }); return T.konto.andereAbgemeldet; } });
}
function passwortDialog(hatPasswort) {
  let schluessel = 0;
  const d = formDialog({ titel: hatPasswort ? T.konto.pwAendern : T.konto.pwSetzenEigen,
    inhalt: [hatPasswort ? pwFeld('alt', T.konto.pwAlt, 'current-password') : null, mitHilfe(pwFeld('neu', T.konto.pwNeu, 'new-password'), T.konto.pwHilfe(MIN)), pwFeld('wdh', T.konto.pwWdh, 'new-password')],
    speichernText: T.konto.pwSpeichern, feldnamen: { passwort: 'neu' }, pruefen: fd => [...(hatPasswort ? leerPruefen(fd, 'alt', T.konto.pwAltFehlt) : []), ...pwPruefen(fd, true)],
    speichern: async fd => {
      const neu = fd.get('neu');
      try { schluessel = (await sende('/api/konto/passwort', hatPasswort ? { alt: fd.get('alt'), neu } : { neu }, 'PUT')).ki_schluessel; }
      catch (e) { throw frisch(e, d, hatPasswort && 'alt'); }
      return T.konto.pwGeaendert;
    }, nachher: () => { if (schluessel) schluesselDialog(schluessel); } });
}
// Der Wechsel beendet keinen Zugangsschlüssel: wer ihn aus Sorge macht, widerruft sie hier gleich mit
function schluesselDialog(n) {
  rueckfrage({ frage: T.konto.kiSchluesselTitel, gegenstand: T.konto.kiSchluesselText(n), folge: T.konto.kiFolge, zurueck: T.ki.widerrufenZurueck, bleibt: T.konto.kiBleibt, tat: T.konto.kiAlleWiderrufen, wartet: T.wartet.widerrufen,
    tun: async () => { await sende('/api/ki/schluessel', undefined, 'DELETE'); return T.konto.kiAlleWiderrufenFertig; } });
}
export async function abmelden() {
  try { await sende('/api/anmeldung/abmelden', {}); }
  catch (e) { if (e.status !== 401) { toast(T.konto.abmeldenOffen, abmelden, T.meldung.nochEinmal); return; } }   // 401: Die Sitzung ist schon beendet
  abschied();
}

// Verwaltung: anlegen, sperren, Rolle, Passwort zurücksetzen, Einladung (SSO), löschen, Passwort-Anmeldung abschalten
export function konten(box) {
  const inhalt = el('div', { class: 'es-inhalt' }, laedtBaender());
  ersetze(box, kopf(T.seiten.konten, null), inhalt);
  kontenLaden(inhalt).catch(e => ersetze(inhalt, e.status === 403 || e.status === 404 || e.status === 400 ? abschnitt('h-leer', T.konto.nurVerwalterTitel, null, satz(T.konto.nurVerwalter)) : ladeFehler(T.laden.konten, e, () => konten(box))));
}
async function kontenLaden(box) {
  const [{ konten: l, lokal_aus, proxy_fehlt }, zustand] = await Promise.all([api('/api/konten'), api('/api/anmeldung/zustand').catch(() => ({}))]);
  const neu = () => kontenLaden(box).catch(e => ersetze(box, ladeFehler(T.laden.konten, e, neu)));
  // Rolle und Entsperren lassen sich ganz zurücknehmen: ein Klick, „Rückgängig“ schickt die Umkehrung
  const aendern = (knopfM, k, daten, umgekehrt, text) => senden(knopfM, T.wartet.speichern, async () => {
    await sende('/api/konten/' + k.id, daten, 'PUT');
    return { text, rueck: zurueckholen(() => sende('/api/konten/' + k.id, umgekehrt, 'PUT'), neu), danach: neu };
  });
  const passwortErlauben = an => sende('/api/konten/einstellungen', { lokal_aus: !an }, 'PUT');
  const zu = !lokal_aus && !(zustand.sso && l.some(k => k.verwalter && k.sso && !k.gesperrt));   // der Server lehnt es dann auch ab (kein_sso_verwalter)
  ersetze(box,
    proxy_fehlt ? hinweis('proxy-fehlt', 'fe', T.konto.proxyTitel, [el('p', null, T.konto.proxyFehlt), satz(T.konto.proxyRat, 'folge')]) : null,
    abschnitt('h-nutzerliste', T.konto.listeTitel(l.length), T.konto.kontenUnter, el('div', { class: 'knopfreihe' }, knopf(T.konto.anlegen, { 'data-schreibt': '', onclick: anlegenDialog }, 'haupt')),
      el('table', { class: 't schmal', 'aria-label': T.seiten.konten },
        el('thead', null, el('tr', null, ['name', 'rolle', 'zustand', 'zuletzt'].map(s => el('th', { scope: 'col', class: s === 'zuletzt' || s === 'rolle' ? 'nb' : null }, T.konto.sp[s])), el('th', { scope: 'col' }, el('span', { class: 'vh' }, T.konto.sp.aktion)))),
        el('tbody', null, l.map(k => el('tr', null, el('th', { scope: 'row' }, k.name, el('span', { class: 'sub nur-schmal' }, k.verwalter ? T.konto.verwalter : T.konto.nutzer)),
          el('td', { class: 'nb' }, k.verwalter ? T.konto.verwalter : T.konto.nutzer),
          el('td', null, k.gesperrt ? el('mark', null, T.konto.gesperrt) : k.einladung_offen ? T.konto.einladungOffen : T.konto.aktiv, el('span', { class: 'sub' }, [k.lokal ? T.konto.passwort : null, k.sso ? T.konto.sso : null].filter(Boolean).join(', ') || T.konto.ohneZugang)),
          el('td', { class: 'nb' }, zeitpunkt(k.zuletzt)),
          el('td', { class: 'n' }, zeilenMenue(k.name, 'konto-' + k.id, [
            [k.verwalter ? T.konto.zuNutzer : T.konto.zuVerwalter, m => aendern(m, k, { verwalter: !k.verwalter }, { verwalter: k.verwalter }, T.konto.rolleGeaendert)],
            k.gesperrt ? [T.konto.entsperren, m => aendern(m, k, { gesperrt: false }, { gesperrt: true }, T.konto.entsperrt)] : [T.konto.sperren + ' …', () => sperrDialog(k)],
            [T.konto.pwSetzen, () => pwSetzenDialog(k)],
            zustand.sso && !k.lokal && !k.sso ? [T.konto.einladung, m => senden(m, T.wartet.anlegen, () => einladung(k))] : null,
            [T.konto.loeschen + ' …', () => loeschDialog(k)]], { text: T.konto.verwalten }))))))),
    abschnitt('h-lokal', T.konto.lokalTitel, null, satz(zu ? T.konto.lokalErst : T.konto.lokalDann, 'folge'),
      schalter('lokal', T.konto.lokalSchalter, !lokal_aus, zu ? { disabled: true } : { 'data-schreibt': '' }, async an => { await passwortErlauben(an); return [an ? T.konto.lokalAn : T.konto.lokalAus, zurueckholen(() => passwortErlauben(!an), neu)]; })));
}
function anlegenDialog() {
  formDialog({ titel: T.konto.anlegen, inhalt: [textFeld('name', T.konto.name, { autocomplete: 'off' }), mitHilfe(pwFeld('neu', T.konto.pwStart, 'new-password'), T.konto.pwStartHilfe(MIN)),
    el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: 'verwalter' }), T.konto.alsVerwalter)],
  speichernText: T.konto.anlegen, wartet: T.wartet.anlegen, feldnamen: { passwort: 'neu' },
  pruefen: fd => [...leerPruefen(fd, 'name', T.feldPflicht.name), ...(fd.get('neu') ? pwPruefen(fd) : [])],      // ohne Passwort: Zugang nur über eine SSO-Einladung
  speichern: async fd => {
    const passwort = fd.get('neu');
    try { await sende('/api/konten', { name: String(fd.get('name')).trim(), ...(passwort ? { passwort } : {}), verwalter: !!fd.get('verwalter') }); }
    catch (e) { throw e.grund === 'name_vergeben' ? feldFehler({ name: T.konto.nameVergeben }) : e; }
    return T.konto.angelegtFertig;
  } });
}
function pwSetzenDialog(k) {
  formDialog({ titel: T.konto.pwSetzen, unter: k.name, inhalt: mitHilfe(pwFeld('neu', T.konto.pwNeu, 'new-password'), T.konto.pwSetzenHilfe(MIN)),
    speichernText: T.konto.pwSpeichern, feldnamen: { passwort: 'neu' }, pruefen: fd => pwPruefen(fd),
    speichern: async fd => { await sende('/api/konten/' + k.id, { passwort: fd.get('neu') }, 'PUT'); return T.konto.pwGesetzt; } });
}
async function einladung(k) {
  const { einladung: e } = await sende(`/api/konten/${k.id}/einladung`, {});
  const feld = el('input', { class: 'feld', readonly: true, value: e.link, onfocus: ev => ev.target.select() });
  setTimeout(() => formDialog({ titel: T.konto.einladungTitel, unter: k.name, abbrechenText: T.akt.schliessen, inhalt: [el('p', null, T.konto.einladungText(e.gueltig_tage)), el('label', null, el('span', null, T.konto.einladungLink), feld)], speichernText: T.konto.kopieren, wartet: T.wartet.kopieren,
    speichern: async () => { try { await navigator.clipboard.writeText(e.link); } catch (_) { feld.select(); return false; } return T.konto.kopiert; } }));
}
function sperrDialog(k) {
  rueckfrage({ frage: T.konto.sperrTitel, gegenstand: k.name, folge: T.konto.sperrFolge, zurueck: T.konto.sperrZurueck, bleibt: T.konto.sperrBleibt, tat: T.konto.sperrKnopf, wartet: T.wartet.sperren,
    tun: async () => { await sende('/api/konten/' + k.id, { gesperrt: true }, 'PUT'); return T.konto.gesperrtFertig; } });
}
function loeschDialog(k) {
  rueckfrage({ frage: T.konto.loeschTitel, gegenstand: k.name, folge: T.konto.loeschText, zurueck: T.akt.nichtZurueck, eintippen: k.name, tat: T.konto.loeschKnopf, wartet: T.wartet.loeschen,
    tun: async fd => { await api('/api/konten/' + k.id, { methode: 'DELETE', daten: { bestaetigung: String(fd.get('bestaetigung')).trim() } }); return T.konto.geloescht; } });
}
