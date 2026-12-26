// Zahlen, Beträge, Datum für die Anzeige (de-DE). Texte stehen in texte.js.
import { T } from './texte.js';

export const nf0 = new Intl.NumberFormat('de-DE', { maximumFractionDigits: 0 });
export const nf1 = new Intl.NumberFormat('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
export const nf2 = new Intl.NumberFormat('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nfStk = new Intl.NumberFormat('de-DE', { maximumFractionDigits: 6 });
export const MINUS = '−';
// „Beträge verbergen“: an, dann gibt kein Formatierer einen Betrag oder eine Stückzahl aus, sondern einen festen Platzhalter,
// dessen Länge nichts über die Zahl verrät (gesetzt und gemerkt in thema.js). Prozente, Kurse je Stück und Datum bleiben.
export const VERBORGEN = { an: false };
export const PLATZ = '••••• €', PLATZ_Z = '•••••';
// Für Texte, die schon fertig vom Server kommen (Fragen, Hinweise, Gründe): Beträge und Stückzahlen darin durch den Platzhalter
// ersetzen; „… EUR je Stück“ ist ein Kurs und bleibt. dom.js wendet das bei „verborgen“ auf jeden Text und title/aria-label an.
// Dazu die Schreibweisen von Kontoauszügen: Währung vor der Zahl („EUR 1.234,56“, „Kauf USD 1.000,00 zu Lasten“), andere
// Währungen, Stückzahlen „STK/NOM: 195“ und Beträge ohne Währung mit zwei Nachkommastellen („- 12,34“); Prozente und Kurse je
// Stück bleiben. Dieselbe Regel hat der Server (lotwise/ki/filter.py); Fallliste für beide: tests/faelle_verbergen.json.
const WAEHRUNG = '(?:€|EUR|Euro|USD|CHF|GBP|JPY|CAD|AUD|NZD|SEK|NOK|DKK|PLN|CZK|HUF|HKD|SGD|CNY|ZAR|TRY)';
const ZAHL = "\\d(?:[\\d.,]|['’](?=\\d{3})|[ \\u00a0](?=\\d{3}\\b)){0,30}", KEIN_TAG = '(?!\\d{1,2}\\.\\d{1,2}\\.\\d{2}|\\d{4}-\\d\\d-)';
// „…03 EUR“ ist ein Bankkonto (Endung und Währung), kein Betrag: bleibt stehen, sonst sähen alle Bankkonten gleich aus
const GELD = new RegExp(`(…\\d{2,4}[ \\u00a0](?:(?!€)${WAEHRUNG})(?![A-Za-z]))|[-−+]?${ZAHL}[ \\u00a0]?${WAEHRUNG}(?![A-Za-z])(?![ \\u00a0]*je\\b)`, 'g');
const GELD_VOR = new RegExp(`(^|[^A-Za-z])(${WAEHRUNG})[ \\u00a0]?[-−+]?[ \\u00a0]?${KEIN_TAG}${ZAHL}(?![ \\u00a0]*(?:€|[A-Z]{3})?[ \\u00a0]*je\\b)`, 'g');
const STUECK = new RegExp(`${ZAHL}[ \\u00a0]*(Stück|Stk\\b\\.?|Anteile?\\b|Aktien?\\b)`, 'g');
const STK_NOM = new RegExp(`\\b(STK/NOM|STK|NOM|Stk\\.|Stück|Nominale?|Nennwert)(:?)[ \\u00a0]*${KEIN_TAG}${ZAHL}`, 'g');
// auch ohne Tausenderpunkt („1234,56“); am Ende abgeschnittene Beträge („12.345,6…“) sind keine ganzen Zahlen mehr
const ABGESCHNITTEN = /[-−+]?[ \u00a0]?\b(?:\d{1,3}(?:\.\d{3}){1,8}(?:,\d{0,20})?|\d{1,3}(?:\.\d{3}){0,8}\.\d{0,2}|\d{1,30},\d{0,20})[ \u00a0]?…/g;
const OHNE_WAEHRUNG = /[-−+]?[ \u00a0]?\b(?:\d{1,3}(?:\.\d{3}){1,8}|\d{1,30}),\d{2}(?!\d|[,.]\d)(?![ \u00a0]*(?:%|(?:€|[A-Z]{3}|Euro)?[ \u00a0]*je\b))/g;
// „1029.90“ und „1,029.90“: Punkt und zwei Nachkommastellen, aber kein Tag („31.12.“, „30.09.2026“) und keine Uhrzeit
const MIT_PUNKT = /(^|[^\d.,:])([-−+]?)(?!\d{1,2}\.(?:0[1-9]|1[0-2])\.)(?:\d{1,3}(?:,\d{3}){1,8}|\d{1,30})\.\d{2}(?!\d|[,.]\d)(?![ \u00a0]*(?:%|Uhr\b|(?:€|[A-Z]{3}|Euro)?[ \u00a0]*je\b))/g;
const betraegeErsetzt = s => s.replace(GELD, (_, konto) => konto || PLATZ).replace(GELD_VOR, `$1$2 ${PLATZ_Z}`).replace(STUECK, PLATZ_Z + ' $1')
  .replace(STK_NOM, `$1$2 ${PLATZ_Z}`).replace(ABGESCHNITTEN, ' ' + PLATZ_Z + '…').replace(OHNE_WAEHRUNG, PLATZ_Z).replace(MIT_PUNKT, `$1${PLATZ_Z}`);
// Der Unterstrich trennt Wörter (Dateinamen), gilt in Suchmustern aber als Buchstabe; ohne Fund bleibt der Text, wie er ist
export function ohneBetraege(s) { const glatt = s.replaceAll('_', ' '), neu = betraegeErsetzt(glatt); return neu === glatt ? s : neu; }
const vz = (s, v, plus) => v < 0 ? MINUS + s : (plus && v > 0 ? '+' + s : s);
export function eur(v, dez = 2, plus = false) {
  if (v == null || !isFinite(v)) return '–';
  if (VERBORGEN.an) return PLATZ;
  const r = dez ? nf2.format(Math.abs(v)) : nf0.format(Math.abs(v));
  if (r === '0' || r === '0,00') return r + ' €';
  return vz(r, v, plus) + ' €';
}
export function pct(v, plus = true) {
  if (v == null || !isFinite(v)) return '–';
  const x = v * 100, r = nf1.format(Math.abs(x));
  if (r === '0,0') return '0,0 %';
  return vz(r, x, plus) + ' %';
}
export const stk = v => v == null ? '–' : VERBORGEN.an ? PLATZ_Z : nfStk.format(v);
export const waehrung = w => w === 'EUR' ? '€' : w || '';
// Betrag ohne Währungszeichen (z. B. mit fremder Währung dahinter)
export const betrag = (v, d = 2) => v == null || !isFinite(v) ? '–' : VERBORGEN.an ? PLATZ_Z : zahlText(v, d);
export const zahlText = (v, d = 2) => v == null || !isFinite(v) ? '' : new Intl.NumberFormat('de-DE', { minimumFractionDigits: d, maximumFractionDigits: Math.max(d, 6) }).format(v);
export const datum = s => s ? s.slice(8, 10) + '.' + s.slice(5, 7) + '.' + s.slice(0, 4) : '–';
// Zeitpunkt aus der API (UTC) als Ortszeit
export function zeitpunkt(s) {
  if (!s) return '–';
  const d = new Date(s);
  return isNaN(d) ? s : d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' }) + ' ' + d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
}
export function dauer(t) {
  if (t == null) return '–';
  if (t < 60) return T.format.tage(t);
  const m = Math.round(t / 30.4375);
  if (m < 12) return T.format.monate(m);
  return T.format.jahre(Math.floor(m / 12), m % 12);
}
export function kompakt(v) {
  if (VERBORGEN.an) return PLATZ;
  const a = Math.abs(v);
  const s = a >= 1e6 ? nf1.format(a / 1e6) + ' ' + T.format.mio : a >= 1e4 ? nf0.format(a / 1e3) + ' ' + T.format.tsd : nf0.format(a);
  return (v < 0 ? MINUS : '') + s + ' €';
}
export const cls = v => v == null || !isFinite(v) || Math.abs(v) < 0.005 ? '' : (v > 0 ? 'pos' : 'neg');
export const heute = () => new Date().toISOString().slice(0, 10);
// Cent-genaue Summe ohne Gleitkommareste
export const cent = v => Math.round(v * 100);
