// Brücke zwischen der Desktop-App (JSON-RPC, eine Nachricht je Zeile, stdin/stdout) und Lotwise (POST /mcp).
// Nur eingebaute Module von Node. Auf stdout stehen nur Nachrichten des Protokolls; der Schlüssel steht nirgends außer im Kopf
// der Anfrage. Umleitungen folgt sie nicht, Zertifikate prüft sie immer.
'use strict';
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const path = require('node:path');
const readline = require('node:readline');
const tls = require('node:tls');
const { randomUUID } = require('node:crypto');

const FRIST_MS = 120000, ANTWORT_MAX = 16 * 1024 * 1024, DATEI_MAX = 50 * 1024 * 1024;
const VERSION = 'io.modelcontextprotocol/protocolVersion';
const NAME = { 'tools/call': 'name', 'prompts/get': 'name', 'resources/read': 'uri' };
const ENDUNGEN = ['.pdf', '.zip', '.csv'];
const ZERTIFIKAT = /CERT|ISSUER|SELF_SIGNED|UNABLE_TO_VERIFY|ALTNAME/;

// Ein nicht ausgefülltes Feld kann als Platzhalter ankommen
const wert = n => { const w = (process.env[n] || '').trim(); return w.startsWith('${') ? '' : w; };
const SCHLUESSEL = wert('LOTWISE_SCHLUESSEL'), ORDNER = wert('LOTWISE_ORDNER'), ZERTDATEI = wert('LOTWISE_ZERTIFIKAT');

class Fehler extends Error {}

const WERKZEUG = {
  name: 'datei_uebertragen', title: 'Datei übertragen',
  description: 'Eine Datei vom Rechner des Menschen an Lotwise übertragen (upload): PDF, ZIP mit PDF oder CSV, höchstens 50 MB, nur aus dem Ordner, den der Mensch '
    + 'in den Einstellungen der Erweiterung gewählt hat. Die Antwort nennt die `datei_id`; damit rufst du `beleg_hochladen` (PDF, ZIP) oder `import_vorschau` (CSV) auf. '
    + 'Übertragen allein bucht nichts.',
  inputSchema: { type: 'object', properties: { pfad: { type: 'string', description: 'Pfad der Datei, ganz oder ab dem gewählten Ordner' } }, required: ['pfad'], additionalProperties: false },
  annotations: { title: 'Datei übertragen', readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false },
};

let ziel = null, zertifikate = null, stand = null;   // stand: ausgehandelte Fassung des älteren Protokolls

function einrichten() {
  if (ziel) return;
  let u;
  try { u = new URL(wert('LOTWISE_ADRESSE')); } catch (e) { throw new Fehler('Die Adresse in den Einstellungen der Lotwise-Erweiterung ist ungültig. Sie sieht aus wie https://lotwise.example.org/mcp.'); }
  if (!/^https?:$/.test(u.protocol) || u.username || u.password) throw new Fehler('Die Adresse in den Einstellungen der Lotwise-Erweiterung muss mit https:// beginnen und darf keine Zugangsdaten enthalten.');
  // URL schreibt Rechnernamen klein und kürzt Schreibweisen von 127.0.0.1; alles andere ginge unverschlüsselt durchs Netz
  if (u.protocol === 'http:' && !['localhost', '127.0.0.1', '[::1]'].includes(u.hostname)) throw new Fehler('Die Adresse in den Einstellungen der Lotwise-Erweiterung muss mit https:// beginnen, sonst ginge der Zugangsschlüssel lesbar durchs Netz. Mit http:// geht es nur, wenn Lotwise auf dem eigenen Rechner läuft (localhost).');
  if (!/^[\x21-\x7e]+$/.test(SCHLUESSEL)) throw new Fehler('In den Einstellungen der Lotwise-Erweiterung fehlt der Zugangsschlüssel. Lege in Lotwise unter Einstellungen, MCP einen an.');
  u.search = u.hash = '';
  u.pathname = u.pathname.replace(/\/+$/, '').replace(/(\/mcp)?$/, '/mcp');
  if (u.protocol === 'https:') {
    // Die mitgelieferten Stellen, die des Betriebssystems (wo Node sie kennt) und die gewählte Datei
    let eigene = [];
    if (ZERTDATEI) {
      try { eigene = [fs.readFileSync(ZERTDATEI, 'utf8')]; } catch (e) { throw new Fehler('Die Datei mit dem Zertifikat lässt sich nicht lesen. Wähle sie in den Einstellungen der Lotwise-Erweiterung neu.'); }
      if (!eigene[0].includes('-----BEGIN CERTIFICATE-----')) throw new Fehler('Die Datei mit dem Zertifikat ist nicht im Format PEM.');
    }
    let system = [];
    try { system = tls.getCACertificates ? tls.getCACertificates('system') : []; } catch (e) { /* dann ohne */ }
    zertifikate = [...tls.rootCertificates, ...system, ...eigene];
  }
  ziel = u;
}

function senden(pfad, kopf, daten) {
  return new Promise((gut, schlecht) => {
    const u = new URL(ziel); u.pathname += pfad;
    const zu_ende = e => schlecht(e instanceof Fehler ? e : new Fehler(netzfehler(e)));
    const r = (u.protocol === 'https:' ? https : http).request(u, {
      method: 'POST', timeout: FRIST_MS, ...(zertifikate ? { ca: zertifikate } : {}),
      headers: { Accept: 'application/json, text/event-stream', Authorization: 'Bearer ' + SCHLUESSEL, 'Content-Length': daten.length, ...kopf },
    }, a => {
      const teile = []; let n = 0;
      a.on('data', t => { n += t.length; if (n > ANTWORT_MAX) r.destroy(new Fehler('Die Antwort von Lotwise ist zu groß.')); else teile.push(t); });
      a.on('end', () => gut({ status: a.statusCode, warten: a.headers['retry-after'], text: Buffer.concat(teile).toString('utf8') }));
      a.on('error', zu_ende);
    });
    r.on('timeout', () => r.destroy(new Fehler('Lotwise hat nicht rechtzeitig geantwortet. Bei einem schreibenden Werkzeug prüfe zuerst, ob die Änderung schon da ist.')));
    r.on('error', zu_ende);
    r.end(daten);
  });
}
function netzfehler(e) {
  const code = String((e && e.code) || '');
  if (ZERTIFIKAT.test(code)) return `Das Zertifikat von ${ziel.host} wird nicht anerkannt (${code}). Hat der Server ein selbst ausgestelltes Zertifikat, wähle in den Einstellungen der Lotwise-Erweiterung die Datei der Zertifizierungsstelle; die Anleitung steht in Lotwise unter Einstellungen, MCP.`;
  return `Lotwise ist unter ${ziel.host} nicht erreichbar${code ? ` (${code})` : ''}. Läuft der Server, und ist dieser Rechner im selben Netz?`;
}
function statusfehler({ status, warten }) {
  if (status === 401) return 'Lotwise nimmt den Zugangsschlüssel nicht an: falsch kopiert, abgelaufen, widerrufen, oder der KI-Zugang ist abgeschaltet. Lege in Lotwise unter Einstellungen, MCP einen neuen an und trage ihn in der Erweiterung ein.';
  if (status === 429) return `Zu viele Anfragen. Warte ${warten ? warten + ' Sekunden' : 'einen Moment'} und versuche es dann noch einmal.`;
  if (status >= 300 && status < 400) return `${ziel.host} leitet auf eine andere Adresse um. Trage in der Erweiterung die Adresse ein, die Lotwise unter Einstellungen, MCP nennt.`;
  if (status === 404) return 'Unter dieser Adresse gibt es keinen KI-Zugang. Stimmt die Adresse, ist er auf dem Server abgeschaltet.';
  if (status === 421 || status === 403) return 'Lotwise lehnt die Anfrage ab, weil die Adresse nicht zu der im Server eingestellten passt. Nimm die Adresse, die Lotwise unter Einstellungen, MCP nennt.';
  if (status === 413) return 'Zu groß für Lotwise.';
  return `Lotwise antwortet mit einem Fehler (${status}).`;
}

const kopfwert = w => /^[\x20-\x7e]*$/.test(w) && w === w.trim() && !/^=\?base64\?.*\?=$/.test(w) ? w : `=?base64?${Buffer.from(w, 'utf8').toString('base64')}?=`;
function koepfe(n) {
  const p = n.params || {}, neu = p._meta && p._meta[VERSION];
  if (typeof neu !== 'string') return stand && n.method !== 'initialize' ? { 'MCP-Protocol-Version': stand } : {};
  const name = p[NAME[n.method]];
  return { 'MCP-Protocol-Version': kopfwert(neu), 'Mcp-Method': kopfwert(String(n.method)), ...(typeof name === 'string' ? { 'Mcp-Name': kopfwert(name) } : {}) };
}

// --- Datei übertragen ---
function lesen(argumente) {
  const { pfad, ...rest } = argumente || {};
  if (Object.keys(rest).length) throw new Fehler('Dieses Werkzeug kennt nur die Angabe pfad.');
  if (typeof pfad !== 'string' || !pfad.trim()) throw new Fehler('Es fehlt der Pfad der Datei.');
  if (!ORDNER) throw new Fehler('Es ist kein Ordner freigegeben. Der Mensch wählt ihn in den Einstellungen der Lotwise-Erweiterung unter „Ordner mit Belegen“.');
  let ordner, datei;
  try { ordner = fs.realpathSync(ORDNER); } catch (e) { throw new Fehler('Den freigegebenen Ordner gibt es nicht mehr. Der Mensch wählt ihn in den Einstellungen der Lotwise-Erweiterung neu.'); }
  const daneben = new Fehler('Diese Datei gibt es im freigegebenen Ordner nicht. Andere Ordner sind gesperrt.');
  const drin = (basis, p) => { const ab = path.relative(basis, p); return ab && ab !== '..' && !ab.startsWith('..' + path.sep) && !path.isAbsolute(ab); };
  // Erst rechnen, dann anfassen: schon das Nachsehen auf einer Netzfreigabe (\\rechner\…) meldete diesen Rechner dort an
  const voll = path.resolve(ordner, pfad);
  if (!drin(ordner, voll) && !drin(path.resolve(ORDNER), voll)) throw daneben;
  try { datei = fs.realpathSync(voll); } catch (e) { throw daneben; }
  if (!drin(ordner, datei)) throw daneben;                          // noch einmal nach dem Auflösen von Verknüpfungen
  if (!ENDUNGEN.includes(path.extname(datei).toLowerCase())) throw new Fehler('Es gehen nur Dateien mit der Endung .pdf, .zip oder .csv.');
  const s = fs.statSync(datei);
  if (!s.isFile()) throw daneben;
  if (s.size > DATEI_MAX) throw new Fehler('Die Datei ist größer als 50 MB. Teile sie auf.');
  return { name: path.basename(datei), daten: fs.readFileSync(datei) };
}
async function uebertragen(argumente) {
  const { name, daten } = lesen(argumente), grenze = 'lotwise-' + randomUUID();
  const sicher = name.replace(/["\\\r\n]/g, '_');
  const a = await senden('/datei', { 'Content-Type': 'multipart/form-data; boundary=' + grenze }, Buffer.concat([
    Buffer.from(`--${grenze}\r\nContent-Disposition: form-data; name="datei"; filename="${sicher}"\r\nContent-Type: application/octet-stream\r\n\r\n`), daten, Buffer.from(`\r\n--${grenze}--\r\n`)]));
  if (a.status === 201) return a.text;
  try { throw new Fehler(JSON.parse(a.text).fehler.text); } catch (e) { throw e instanceof Fehler ? e : new Fehler(statusfehler(a)); }
}

// --- Nachrichten ---
const schreiben = n => process.stdout.write(JSON.stringify(n) + '\n');
async function bearbeiten(n) {
  const frage = n.id !== undefined && n.id !== null && n.method !== undefined;
  const antwort = r => { if (frage) schreiben({ jsonrpc: '2.0', id: n.id, ...r }); };
  try {
    einrichten();
    if (frage && n.method === 'tools/call' && n.params && n.params.name === WERKZEUG.name) {
      let text, isError = false;
      try { text = await uebertragen(n.params.arguments); }
      catch (e) { if (!(e instanceof Fehler)) throw e; isError = true; text = JSON.stringify({ fehler: { text: e.message } }); }
      const neu = n.params._meta && n.params._meta[VERSION];
      return antwort({ result: { content: [{ type: 'text', text }], isError, ...(neu ? { resultType: 'complete' } : {}) } });
    }
    const a = await senden('', { 'Content-Type': 'application/json', ...koepfe(n) }, Buffer.from(JSON.stringify(n)));
    if (!frage) return;
    let r = null;
    try { r = JSON.parse(a.text); } catch (e) { /* leer oder kein JSON */ }
    if (!r || r.jsonrpc !== '2.0') return antwort({ error: { code: -32000, message: a.status === 200 ? 'Unter dieser Adresse antwortet etwas anderes als Lotwise.' : statusfehler(a) } });
    if (n.method === 'initialize' && r.result) stand = r.result.protocolVersion;
    // Nur wer schreiben darf (dann gibt es datei_upload_anfordern), kann Dateien übertragen
    if (n.method === 'tools/list' && r.result && Array.isArray(r.result.tools) && r.result.tools.some(w => w.name === 'datei_upload_anfordern')) r.result.tools.push(WERKZEUG);
    schreiben(r);
  } catch (e) {
    antwort({ error: { code: -32000, message: e instanceof Fehler ? e.message : 'Unerwarteter Fehler in der Lotwise-Erweiterung.' } });
  }
}

readline.createInterface({ input: process.stdin, crlfDelay: Infinity }).on('line', zeile => {
  if (!zeile.trim()) return;
  let n;
  try { n = JSON.parse(zeile); } catch (e) { return schreiben({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'Kein gültiges JSON' } }); }
  if (!n || typeof n !== 'object' || Array.isArray(n)) return schreiben({ jsonrpc: '2.0', id: null, error: { code: -32600, message: 'Eine einzelne Nachricht erwartet' } });
  bearbeiten(n);
});
process.stdout.on('error', () => process.exit(0));   // die App ist weg
