// Seiten Anmelden und Einrichten. Ohne Inline-Skripte und style-Attribute (CSP); Texte nur über textContent.
const $ = (id) => document.getElementById(id);
const seite = document.body.dataset.seite;
const q = new URLSearchParams(location.search);
// Der Code einer Einladung steht hinter dem #, das kein Browser mitschickt; in älteren Einladungen noch als ?einladung=
const EINLADUNG = new URLSearchParams(location.hash.slice(1)).get('einladung') || q.get('einladung');
addEventListener('hashchange', () => location.reload());   // eine Einladung, eingefügt in den Tab, der diese Seite schon zeigt

try {   // Darstellung wie in der App (oberflaeche/js/thema.js)
  const t = localStorage.getItem('lotwise.thema');
  if (t === 'hell') document.documentElement.setAttribute('data-theme', 'light');
  if (t === 'dunkel') document.documentElement.setAttribute('data-theme', 'dark');
} catch (e) { /* ohne Speicher */ }

const FEHLER = {
  kein_konto: 'Zu dieser Anmeldung über SSO gibt es hier kein Konto. Melde dich mit Passwort an und verknüpfe SSO unter „Mein Konto“, oder lass dir eine Einladung schicken.',
  gesperrt: 'Dieses Konto ist gesperrt.',
  sso_vergeben: 'Diese Anmeldung über SSO ist schon mit einem anderen Konto verknüpft.',
  state: 'Die Anmeldung über SSO ist abgelaufen oder wurde schon benutzt. Bitte noch einmal.',
  browser: 'Die Anmeldung über SSO wurde in einem anderen Browser begonnen. Bitte hier noch einmal starten.',
  anbieter: 'Die Anmeldung über SSO wurde abgebrochen.',
  einladung: 'Die Einladung ist ungültig oder abgelaufen.',
  abgemeldet: 'Du warst inzwischen abgemeldet. Melde dich an und verknüpfe SSO dann erneut.',
  beschaeftigt: 'Gerade melden sich viele über SSO an. Versuch es gleich noch einmal.',
  sso: 'Die Anmeldung über SSO ist fehlgeschlagen. Versuch es noch einmal; bleibt es so, steht der Grund im Log.',
};

function melden(text) {
  const m = $('meldung');
  m.textContent = text || '';
  m.hidden = !text;
  ssoErklaeren();
}

// „SSO“ ist dort erklärt, wo es zuerst steht: gepunktet, beim Darüberfahren, mit der Tastatur und beim Antippen, wie in der App
// (oberflaeche/js/ui/erklaerung.js; diese Seiten laden die App nicht).
const SSO = 'SSO (Single Sign-on): die Anmeldung über einen gemeinsamen Anmeldedienst, zum Beispiel Authelia oder Keycloak auf deinem eigenen Server. Damit meldest du dich an mehreren Stellen gleich an.';
function ssoErklaeren() {
  for (const w of document.querySelectorAll('.wort')) w.replaceWith(w.textContent);
  if ($('sso-erklaerung')) $('sso-erklaerung').remove();
  const da = [$('einladung-text'), $('meldung'), $('sso')].find(n => n && !n.closest('[hidden]') && /\bSSO\b/.test(n.textContent));
  if (!da) return;
  da.normalize();
  const blase = Object.assign(document.createElement('p'), { id: 'sso-erklaerung', className: 'blase', hidden: true, textContent: SSO });
  let ziel = da;
  const text = [...da.childNodes].find(n => n.nodeType === 3 && /\bSSO\b/.test(n.data)), rest = text.splitText(text.data.search(/\bSSO\b/)), wort = document.createElement('span');
  rest.splitText(3);
  wort.className = 'wort'; wort.textContent = 'SSO';
  rest.replaceWith(wort);
  if (da !== $('sso')) {                 // im Knopf steht kein zweites Bedienelement: dort erklärt er sich als Ganzes
    ziel = wort; ziel.tabIndex = 0; ziel.setAttribute('role', 'button');
    ziel.addEventListener('click', () => { blase.hidden = false; });
  }
  ziel.setAttribute('aria-describedby', blase.id);
  da.after(blase);
  for (const [was, zu] of [['mouseenter', false], ['focus', false], ['mouseleave', true], ['blur', true]]) ziel.addEventListener(was, () => { blase.hidden = zu; });
  ziel.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') blase.hidden = true; });
}

async function senden(pfad, inhalt) {
  let r;
  try {
    r = await fetch(pfad, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(inhalt), credentials: 'same-origin' });
  } catch (e) {
    return { ok: false, text: 'Keine Verbindung zum Server.' };
  }
  const daten = await r.json().catch(() => ({}));
  if (r.ok) return { ok: true, daten };
  const f = daten.fehler || {};
  // Was der Server zu einem Feld sagt, steht am Feld (beanstanden)
  if (f.felder && Object.keys(f.felder).length) return { ok: false, text: f.text || 'Das hat nicht geklappt.', felder: f.felder };
  if (f.code === 'bremse') return { ok: false, text: `Zu viele Fehlversuche. Bitte warte ${f.warten} Sekunden.` };
  return { ok: false, status: r.status, text: f.text || 'Das hat nicht geklappt.' };
}

// Dieselben Regeln wie in den Eingabefenstern der App (docs/gestaltung.md 6), hier von Hand, weil diese Seiten die App nicht laden:
// ein Satz an jedem Feld, das nicht stimmt, bis dort etwas geändert wird; der Fokus geht ins erste davon.
function amFeld(form, name, satz) {
  const f = form.elements[name], id = 'fehlt-' + name, alt = $(id);
  if (alt) alt.remove();
  const s = document.createElement('span'), hilfe = f.dataset.hilfe || '';
  s.className = 'feldfehler'; s.id = id; s.textContent = satz;
  f.closest('label').append(s);
  f.setAttribute('aria-invalid', 'true');
  f.setAttribute('aria-describedby', (hilfe + ' ' + id).trim());
  f.addEventListener('input', () => {
    s.remove(); f.removeAttribute('aria-invalid');
    if (hilfe) f.setAttribute('aria-describedby', hilfe); else f.removeAttribute('aria-describedby');
  }, { once: true });
  return f;
}
function beanstanden(form, l) {
  const felder = l.map(([name, satz]) => amFeld(form, name, satz));
  if (felder.length) felder[0].focus();
  return felder.length > 0;
}
const leer = (form, saetze) => Object.entries(saetze).filter(([name]) => !form.elements[name].value.trim());
const alsSatz = (grund) => grund[0].toUpperCase() + grund.slice(1) + (/[.!?]$/.test(grund) ? '' : '.');

// Beim Warten bleibt der Knopf fokussierbar und sagt, was geschieht. Zurück: die Rückstellung
function warten(knopf, text) {
  const ruhe = knopf.textContent;
  knopf.setAttribute('aria-disabled', 'true'); knopf.textContent = text;
  return () => { knopf.removeAttribute('aria-disabled'); knopf.textContent = ruhe; };
}

async function anmeldenSeite(z) {
  if (z.einrichtung) { location.replace('einrichten.html'); return; }
  if (z.angemeldet && !EINLADUNG && !q.get('neu')) { location.replace('/'); return; }
  const einladung = EINLADUNG;
  if (einladung) history.replaceState(null, '', location.pathname);   // Einmal-Code nicht in Verlauf und Lesezeichen
  const fehler = q.get('fehler');
  if (fehler) melden(Object.hasOwn(FEHLER, fehler) ? FEHLER[fehler] : FEHLER.sso);
  const form = $('lokal');
  form.hidden = !z.lokal || !!einladung;
  $('fuss').hidden = !!einladung;                                      // eine Einladung kennt kein Passwort
  if (z.sso) {
    $('sso-block').hidden = false;
    $('oder').hidden = form.hidden;
    $('sso').textContent = 'Mit ' + z.sso.name + (einladung ? ' verbinden' : ' anmelden');
    $('einladung-text').textContent = `Du bist eingeladen. Melde dich einmal mit ${z.sso.name === 'SSO' ? 'SSO' : z.sso.name + ' (SSO)'} an, dann ist dein Konto damit verknüpft.`;
    $('einladung-text').hidden = !einladung;
    ssoErklaeren();
    $('sso').addEventListener('click', async () => {
      if ($('sso').getAttribute('aria-disabled')) return;
      const wieder = warten($('sso'), 'Wird weitergeleitet …');
      const r = await senden('/api/anmeldung/oidc/start', { ziel: q.get('ziel'), einladung });
      if (r.ok) location.assign(r.daten.weiter);
      else { wieder(); melden(r.text); }
    });
  }
  if (!z.lokal && !z.sso) melden('Gerade kann sich hier niemand anmelden. Sag bitte der Person Bescheid, die Lotwise verwaltet: Die Anmeldung mit Passwort ist abgeschaltet und die Anmeldung über SSO ist nicht eingerichtet (Anleitung: docs/anmeldung.md, Befehl „konto lokal-an“).');
  if (!form.hidden) form.elements.name.focus();
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const knopf = form.querySelector('button'), name = form.elements.name.value, passwort = form.elements.passwort.value;
    if (knopf.getAttribute('aria-disabled')) return;
    melden();
    if (beanstanden(form, leer(form, { name: 'Gib deinen Namen ein.', passwort: 'Gib dein Passwort ein.' }))) return;
    const wieder = warten(knopf, 'Wird angemeldet …');
    const r = await senden('/api/anmeldung/lokal', { name, passwort, ziel: q.get('ziel') });
    if (r.ok) { location.assign(r.daten.ziel); return; }
    wieder();
    melden(r.text);
    form.elements.passwort.value = '';
    form.elements.passwort.focus();
  });
}

async function einrichtenSeite(z) {
  if (!z.einrichtung) { location.replace('./'); return; }
  const form = $('einrichten');
  form.elements.code.focus();
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const e = form.elements, knopf = form.querySelector('button'), kurz = e.passwort.value.length < 12;
    if (knopf.getAttribute('aria-disabled')) return;
    melden();
    if (beanstanden(form, [...leer(form, { code: 'Gib den Einrichtungscode ein.', name: 'Gib einen Namen ein.' }), ...(kurz ? [['passwort', 'Das Passwort braucht mindestens 12 Zeichen.']] : []),
      ...(!e.wiederholt.value ? [['wiederholt', 'Gib das Passwort noch einmal ein.']] : !kurz && e.passwort.value !== e.wiederholt.value ? [['wiederholt', 'Die beiden Passwörter sind verschieden.']] : [])])) return;
    const wieder = warten(knopf, 'Wird angelegt …');
    const r = await senden('/api/anmeldung/einrichten', { code: e.code.value, name: e.name.value, passwort: e.passwort.value });
    if (r.ok) { location.assign(r.daten.ziel); return; }
    wieder();
    const am = Object.entries(r.felder || {}).filter(([name]) => e[name]);
    if (r.status === 401) beanstanden(form, [['code', 'Der Code stimmt nicht.']]);
    else if (!beanstanden(form, am.map(([name, grund]) => [name, grund === 'Pflichtfeld' ? 'Bitte ausfüllen.' : alsSatz(String(grund))]))) melden(r.text);
  });
}

async function start() {
  let z;
  try {
    const r = await fetch('/api/anmeldung/zustand', { credentials: 'same-origin' });
    z = await r.json();
    if (!r.ok) {   // Server gestört (z. B. Speicher voll): nichts über Anmeldewege behaupten
      melden(((z.fehler || {}).text || 'Fehler im Server.') + ' Bitte versuch es gleich noch einmal.');
      return;
    }
  } catch (e) {
    melden('Keine Verbindung zum Server.');
    return;
  }
  $('ohne-https').hidden = z.https || location.hostname === '127.0.0.1' || location.hostname === 'localhost';
  if (z.quellcode) {   // AGPL Abschnitt 13: Nutzer übers Netz bekommen den Quellcode dieser Installation
    const a = document.createElement('a');
    Object.assign(a, { href: z.quellcode, rel: 'noopener', target: '_blank', textContent: 'Quellcode' });
    $('lizenz').append(' Zum ', a, '.');
  }
  if (seite === 'einrichten') await einrichtenSeite(z); else await anmeldenSeite(z);
}

start();
