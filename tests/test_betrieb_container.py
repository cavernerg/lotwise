"""Container: Dockerfile, Paketliste mit Hashes, compose.yml. Prüft die Dateien; Bauen und Starten stehen im Bericht."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
BETRIEB = WURZEL / "betrieb"
DOCKERFILE = (BETRIEB / "Dockerfile").read_text(encoding="utf-8")
HEIM = re.compile(r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.[1-9]\d{0,2}\b")   # Adressen eines Hauses


def _anweisungen(text):
    return [z.strip() for z in text.replace("\\\n", " ").splitlines() if z.strip() and not z.strip().startswith("#")]


def test_requirements_stimmen_mit_uv_lock():
    if not shutil.which("uv"):
        pytest.skip("uv fehlt")
    r = subprocess.run(["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-header", "--format", "requirements-txt"],
                       cwd=WURZEL, capture_output=True, text=True, check=True)
    assert r.stdout.replace("\r\n", "\n") == (BETRIEB / "requirements.txt").read_text(encoding="utf-8").replace("\r\n", "\n"), \
        "betrieb/requirements.txt neu erzeugen (Befehl steht im Dockerfile)"


def test_jedes_paket_ist_festgelegt_und_hat_hashes():
    text = (BETRIEB / "requirements.txt").read_text(encoding="utf-8").replace("\\\n", " ")
    pakete = [z for z in text.splitlines() if z and not z.lstrip().startswith("#")]
    assert len(pakete) >= 10
    for z in pakete:
        assert re.match(r"[A-Za-z0-9_.-]+==[0-9][^ ]*( ;[^-]*)? +--hash=sha256:[0-9a-f]{64}", z), z[:60]


def test_basis_per_digest_und_nicht_root():
    a = _anweisungen(DOCKERFILE)
    assert re.fullmatch(r"FROM python:3\.13-slim@sha256:[0-9a-f]{64}", a[0])
    assert any(re.fullmatch(r"USER 10001:10001", x) for x in a)
    assert a.index(next(x for x in a if x.startswith("USER"))) > a.index(next(x for x in a if x.startswith("COPY lotwise")))
    assert not any(x.startswith("USER root") for x in a)


def test_pakete_nur_als_wheels_mit_hash():
    a = " ".join(_anweisungen(DOCKERFILE))
    assert "pip install --require-hashes --only-binary :all: --no-deps -r /tmp/requirements.txt" in a
    assert "tzdata" in a


def test_healthcheck_pfad_und_start_ohne_umweg():
    a = _anweisungen(DOCKERFILE)
    assert any(x.startswith("HEALTHCHECK") and "/healthz" in x for x in a)
    assert 'CMD ["python", "-m", "lotwise"]' in a and 'VOLUME ["/daten"]' in a and "ENV" in " ".join(a)


def test_nur_noetiges_im_image():
    kopiert = [x.split()[1] for x in _anweisungen(DOCKERFILE) if x.startswith("COPY")]
    assert kopiert == ["betrieb/requirements.txt", "lotwise", "oberflaeche", "LICENSE"]
    ignore = (WURZEL / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert ignore[:2] == ["# Der Build-Kontext ist die Wurzel des Repos; hinein kommt nur, was das Image braucht.", "*"]
    assert {"!lotwise", "!oberflaeche", "!betrieb/requirements.txt", "!LICENSE", "!NOTICE.md"} <= set(ignore)


def _compose(*weg):
    """Zeilen unter einem Schlüssel der compose.yml, ohne Kommentare. Als Text gelesen: PyYAML ist absichtlich kein Paket des Projekts."""
    zeilen = [re.sub(r"\s+#.*", "", z).rstrip() for z in (WURZEL / "compose.yml").read_text(encoding="utf-8").splitlines()]
    zeilen = [z for z in zeilen if z and not z.startswith("#")]
    for tiefe, name in enumerate(weg):
        anfang = zeilen.index("  " * tiefe + name + ":") + 1
        ende = next((i for i, z in enumerate(zeilen[anfang:], anfang) if not z.startswith("  " * (tiefe + 1))), len(zeilen))
        zeilen = zeilen[anfang:ende]
    return [z.strip() for z in zeilen]


def test_compose_gehaertet():
    s = _compose("services", "lotwise")
    assert {"read_only: true", "cap_drop: [ALL]", "restart: unless-stopped", 'user: "${LOTWISE_UID:-10001}:${LOTWISE_GID:-10001}"'} <= set(s)
    assert _compose("services", "lotwise", "security_opt") == ["- no-new-privileges:true"]
    assert [z.split(":")[0] for z in _compose("services", "lotwise", "tmpfs")] == ["- /tmp"]
    assert any(re.fullmatch(r"image: \$\{LOTWISE_IMAGE:-.+\}", z) for z in s)
    assert any(re.fullmatch(r"pids_limit: \d+", z) for z in s) and any(re.fullmatch(r"mem_limit: \d+m", z) for z in s)


def test_compose_port_nur_lokal_und_daten_im_volume():
    assert _compose("services", "lotwise", "ports") == ['- "127.0.0.1:${LOTWISE_PORT_AUSSEN:-8000}:8000"']
    assert _compose("services", "lotwise", "volumes") == ["- lotwise-daten:/daten"] and _compose("volumes") == ["lotwise-daten:"]


def test_compose_laeuft_ohne_sso_und_nennt_nur_lotwise_variablen():
    env = dict(z.split(": ", 1) for z in _compose("services", "lotwise", "environment"))
    assert all(k.startswith("LOTWISE_") or k == "TZ" for k in env) and "LOTWISE_QUELLCODE_URL" in env
    assert not any("OIDC" in k for k in env)   # SSO-Zeilen sind auskommentiert
    assert env["LOTWISE_BASIS_URL"] == "${LOTWISE_BASIS_URL:-http://localhost:8000}"


ABLAEUFE = sorted(p.name for p in (WURZEL / ".github" / "workflows").iterdir())
IMAGE, REPO = "ghcr.io/cavernerg/lotwise", "https://github.com/cavernerg/lotwise"


def _ablauf(name):
    return (WURZEL / ".github" / "workflows" / name).read_text(encoding="utf-8")


def _schritt(ablauf, name):
    """Der Befehl (run) eines Schritts, ohne Einrückung."""
    m = re.search(r"- name: " + re.escape(name) + r"\n(?: {8}(?!run)\S.*\n(?: {10,}.*\n)*)* {8}run: \|\n((?: {10}.*\n)+)", ablauf)
    assert m, name
    return re.sub(r"(?m)^ {10}", "", m[1])


def test_compose_nennt_image_und_quellcode_des_projekts():
    assert f"image: ${{LOTWISE_IMAGE:-{IMAGE}:latest}}" in _compose("services", "lotwise")
    assert f"LOTWISE_QUELLCODE_URL: ${{LOTWISE_QUELLCODE_URL:-{REPO}}}" in _compose("services", "lotwise", "environment")
    assert "image: lotwise:local" in (WURZEL / "compose.build.yml").read_text(encoding="utf-8")


def test_schnellstart_laedt_das_image_und_beschreibt_das_selbst_bauen():
    for name in ("README.md", "README.de.md"):
        t = (WURZEL / name).read_text(encoding="utf-8")
        laden, bauen = t.index(f"git clone {REPO}.git"), t.index("docker compose -f compose.yml -f compose.build.yml build")
        assert laden < t.index("docker compose up -d") < bauen, name                # Herunterladen zuerst, Bauen als zweiter Weg
        assert "LOTWISE_IMAGE=lotwise:local" in t[laden:bauen], name                # sonst startet `up` das heruntergeladene Image
        assert "docker compose pull\ndocker compose up -d" in t and f"docker rmi {IMAGE}" in t, name
        assert f"`{REPO}`" in t, name                                              # Vorgabe der Quellcode-Adresse


def test_veroeffentlichung_nach_ghcr_ohne_hinterlegte_geheimnisse():
    for name in ABLAEUFE:
        ablauf = _ablauf(name)
        assert "docker.io" not in ablauf and "dockerhub" not in ablauf.lower() and "docker hub" not in ablauf.lower(), name
        assert not re.search(r"\$\{\{[^}]*\b(secrets|vars)\.|secrets: *inherit", ablauf), name
        assert name == "release.yml" or not re.search(r"(?m)^ +packages: write", ablauf), name
    kopf, auftrag = _ablauf("release.yml").split("\n  image:\n")
    assert not re.search(r"(?m)^ +packages: write", kopf) and re.search(r"permissions:\n +contents: read\n +packages: write\n", auftrag)   # nur dieser Auftrag darf schreiben
    bild = _ablauf("image.yml")
    assert "registry: ghcr.io" in bild and "password: ${{ github.token }}" in bild and "images: ghcr.io/${{ github.repository }}" in bild


def _auftraege(name):
    """Name des Auftrags → sein Text."""
    teile = re.split(r"(?m)^  ([a-z]+):\n", _ablauf(name).split("\njobs:\n")[1])
    return dict(zip(teile[1::2], teile[2::2]))


def test_probelauf_faehrt_dasselbe_wie_die_veroeffentlichung_und_veroeffentlicht_nichts():
    probe, release = _auftraege("probe.yml"), _auftraege("release.yml")
    assert set(probe) == {"tests", "image"} and set(release) == {"tag", "tests", "image"}
    for auftraege, hochladen in ((probe, "false"), (release, "true")):
        assert "uses: ./.github/workflows/tests.yml\n" in auftraege["tests"]
        assert "needs: tests\n" in auftraege["image"] and "uses: ./.github/workflows/image.yml\n" in auftraege["image"]
        assert re.findall(r"publish: (\S+)", auftraege["image"]) == [hochladen]
        assert "if:" not in auftraege["tests"] + auftraege["image"]                    # sonst liefe das Bild auch nach roten Tests
    assert "needs: tag\n" in release["tests"] and "Tag matches the version" in release["tag"]
    kopf = _ablauf("probe.yml").split("\njobs:\n")[0]
    assert "workflow_dispatch:" in kopf and "branches: [main]" in kopf and "tags:" not in kopf
    bild = _ablauf("image.yml")
    assert re.search(r"- if: \$\{\{ inputs\.publish \}\}\n +uses: docker/login-action@", bild)
    assert re.findall(r"(?m)^ +push: (.+)$", bild) == ["${{ inputs.publish }}"]


def test_ablauf_laesst_alle_tests_laufen_und_zeigt_jeden_fehler():
    tests = _ablauf("tests.yml")
    laeufe = re.findall(r"\b(browser|server|timing) (\d+)/(\d+)", tests)
    for art, n in (("browser", 8), ("server", 3), ("timing", 1)):
        assert [(int(k), int(m)) for a, k, m in laeufe if a == art] == [(k, n) for k in range(1, n + 1)], art   # jeder Teil genau einmal
    befehl = _schritt(tests, "Run the tests")
    assert 'pytest -q tests/oberflaeche -m "not messung"' in befehl and 'pytest -q tests --ignore=tests/oberflaeche -m "not messung"' in befehl
    assert "pytest -q tests -m messung" in befehl and 'node --test "tests/js/**/*.test.js"' in tests
    assert not re.search(r"(^|\s)(-x|--maxfail\S*|--exitfirst)(\s|$)", befehl) and "fail-fast: false" in tests and "continue-on-error" not in tests
    assert "path: ${{ runner.temp }}/photos/fehler/" in tests and "LOTWISE_FOTOS: ${{ runner.temp }}/photos\n" in tests   # nur die Fotos gescheiterter Tests


def test_auftrag_node_hat_was_die_js_tests_aufrufen():
    """Je Befehl, den ein Test unter tests/js startet, der Schritt, der ihn mitbringt."""
    bringt = {"uv": "uses: astral-sh/setup-uv@", "node": "uses: actions/setup-node@"}
    quellen = "\n".join(p.read_text(encoding="utf-8") for p in sorted((WURZEL / "tests" / "js").glob("*.js")))
    starts = re.findall(r"\b(?:spawn|spawnSync|execFile|execFileSync|exec|execSync|fork)\(([^,)]+)", quellen)
    befehle = {"node" if b.strip() == "process.execPath" else b.strip().strip("'\"") for b in starts}
    node = _auftraege("tests.yml")["node"]
    assert "uv" in befehle and [b for b in befehle if b not in bringt or bringt[b] not in node] == []
    assert node.index("uv sync --frozen") < node.index("node --test")


def test_jeder_auftrag_hat_eine_zeitgrenze():
    for name in ABLAEUFE:
        for auftrag, text in _auftraege(name).items():
            assert "timeout-minutes:" in text or "uses: ./.github/workflows/" in text, (name, auftrag)


def test_veroeffentlichung_bricht_ab_wenn_das_image_nicht_zum_repository_passt(tmp_path):
    befehl = _schritt(_ablauf("tests.yml"), "compose.yml names the image of this repository")      # vor dem Bauen: image wartet auf tests
    sh = shutil.which("sh")
    if not sh:
        pytest.skip("sh fehlt")
    compose = (WURZEL / "compose.yml").read_text(encoding="utf-8")
    vorgabe = re.search(r"\$\{LOTWISE_IMAGE:-[^}]*\}", compose)[0]
    for bild, repo, code in ((vorgabe, "cavernerg/lotwise", 0), (vorgabe, "Cavernerg/Lotwise", 0), (vorgabe, "example/lotwise", 1),
                             ("${LOTWISE_IMAGE:-lotwise:local}", "cavernerg/lotwise", 1), ("${LOTWISE_IMAGE:-}", "cavernerg/lotwise", 1),
                             ("${LOTWISE_IMAGE:-ghcr.io/cavernerg/lotwise-alt:latest}", "cavernerg/lotwise", 1)):
        (tmp_path / "compose.yml").write_text(compose.replace(vorgabe, bild), encoding="utf-8", newline="\n")
        r = subprocess.run([sh, "-e", "-c", befehl], cwd=tmp_path, capture_output=True, text=True, env={**os.environ, "GITHUB_REPOSITORY": repo})
        assert r.returncode == code, (bild, repo, r.stdout, r.stderr)


def test_schwachstellenpruefung_woechentlich_und_vor_jeder_veroeffentlichung():
    pruefung, tests, bau = _ablauf("pruefung.yml"), _ablauf("tests.yml"), _ablauf("image.yml")
    assert re.search(r"schedule:\n +- cron: \"\d+ \d+ \* \* \d\"", pruefung) and "workflow_dispatch:" in pruefung
    assert "secrets." not in pruefung and re.search(r"(?m)^permissions:\n  contents: read\n\n", pruefung)
    pakete = "Known vulnerabilities in the Python packages"
    befehl = _schritt(pruefung, pakete)
    assert befehl == _schritt(tests, pakete)                                         # derselbe Schritt an beiden Stellen
    assert "betrieb/requirements.txt" in befehl and "--fail-on critical" in befehl
    bild = _schritt(pruefung, "Known vulnerabilities in the published image")
    assert "ghcr.io/" in bild and "GITHUB_REPOSITORY" in bild and "--fail-on" in bild
    # das eben gebaute Image, bevor es hochgeladen wird, mit derselben Grenze wie jeden Montag das veröffentlichte
    schranke = "grype docker:lotwise:scan --only-fixed --fail-on high"
    assert "--only-fixed --fail-on high" in bild and bau.index("tags: lotwise:scan") < bau.index(schranke) < bau.index("docker/login-action")
    fassungen = re.findall(r"github\.com/anchore/grype/cmd/grype@(\S+)", pruefung + tests + bau)
    assert len(fassungen) == 3 and len(set(fassungen)) == 1 and re.fullmatch(r"v\d+\.\d+\.\d+", fassungen[0])      # fester Stand
    for zeile in re.findall(r"uses: (\S+)", "".join(map(_ablauf, ABLAEUFE))):
        assert re.search(r"@[0-9a-f]{40}$", zeile) or zeile.startswith("./.github/workflows/"), zeile


INTERN = {"LOTWISE_ENTWICKLUNG", "LOTWISE_HOST", "LOTWISE_OBERFLAECHE", "LOTWISE_PFAD", "LOTWISE_PORT", "LOTWISE_VERSION"}   # setzt das Image oder nur die Entwicklung


def test_jede_einstellung_der_app_ist_beschrieben():
    code = "\n".join(p.read_text(encoding="utf-8") for p in (WURZEL / "lotwise").rglob("*.py"))
    texte = "\n".join(p.read_text(encoding="utf-8") for p in (WURZEL / "compose.yml", *(WURZEL / "docs").glob("*.md")))
    namen = set(re.findall(r'"(LOTWISE_[A-Z_]*[A-Z])"', code)) - INTERN
    assert len(namen) > 20 and not sorted(n for n in namen if not re.search(rf"\b{n}\b", texte))


NUR_COMPOSE = {"LOTWISE_IMAGE", "LOTWISE_PORT_AUSSEN", "LOTWISE_UID", "LOTWISE_GID"}   # wertet Docker aus, nicht die App


def test_jede_genannte_einstellung_kommt_aus_der_env_datei_in_der_app_an():
    """Die Anleitung sagt: alles in `.env`. Dafür gibt compose.yml dem Container die Datei ganz mit, und kein fester Wert unter
    `environment:` (der ginge vor) verdeckt eine genannte Einstellung."""
    texte = {d.name: d.read_text(encoding="utf-8") for d in (WURZEL / "README.md", WURZEL / "README.de.md", WURZEL / "compose.yml",
                                                              *(WURZEL / "docs").glob("*.md"))}
    genannt = {n for t in texte.values() for n in re.findall(r"\bLOTWISE_[A-Z_]*[A-Z]\b", t)}
    assert len(genannt) > 25 and NUR_COMPOSE <= genannt
    assert _compose("services", "lotwise", "env_file") == ["- path: .env", "required: false"]
    env = dict(z.split(": ", 1) for z in _compose("services", "lotwise", "environment"))
    durchgereicht = {k for k, v in env.items() if v.startswith("${" + k + ":-")}
    fest = set(env) - durchgereicht - {"TZ"}
    assert fest == {"LOTWISE_PFAD", "LOTWISE_HOST", "LOTWISE_PORT"}          # gehören zum Image; ein Eintrag in .env ändert sie nicht
    code = "\n".join(p.read_text(encoding="utf-8") for p in (WURZEL / "lotwise").rglob("*.py"))
    compose = "\n".join(_compose())
    for n in sorted(genannt - fest):
        if n in NUR_COMPOSE:
            assert "${" + n + ":-" in compose, n
        else:
            assert f'"{n}"' in code, f"{n} liest die App nicht"
    for name in ("README.md", "README.de.md"):
        assert "`.env`" in texte[name] and "2.24" in texte[name], name      # env_file mit „required“ kennt Compose erst ab 2.24


def test_keine_umgebung_eines_hauses_in_den_betriebsdateien():
    for datei in (*WURZEL.glob("compose*.yml"), BETRIEB / "Dockerfile", WURZEL / ".dockerignore"):
        assert not HEIM.search(datei.read_text(encoding="utf-8")), datei.name


def test_override_beispiel_ist_ganz_auskommentiert():
    zeilen = (WURZEL / "compose.override.example.yml").read_text(encoding="utf-8").splitlines()
    assert zeilen and all(not z.strip() or z.lstrip().startswith("#") for z in zeilen)


def test_pakete_der_meldungen_im_image_ohne_pyyaml():
    """Meldungen brauchen apprise (Versand) und cryptography (Zugangsdaten der Meldewege); PyYAML bleibt draußen: apprise
    importiert und sendet ohne, Konfigurationsdateien nutzt Lotwise nicht. Der KI-Zugang (mcp) braucht es auch nicht."""
    pakete = {n.casefold() for n in re.findall(r"^([A-Za-z0-9_.-]+)==", (BETRIEB / "requirements.txt").read_text(encoding="utf-8"), re.M)}
    assert {"apprise", "cryptography", "mcp"} <= pakete
    assert "pyyaml" not in pakete


def test_notice_nennt_jedes_paket_des_images():
    pakete = re.findall(r"^([A-Za-z0-9_.-]+)==([^ \\]+)", (BETRIEB / "requirements.txt").read_text(encoding="utf-8"), re.M)
    notice = (WURZEL / "NOTICE.md").read_text(encoding="utf-8").casefold()
    for name, version in pakete:
        zeile = next((z for z in notice.splitlines() if z.startswith("| ") and name.casefold().replace("-", "") in z.replace("-", "").replace(" ", "")), "")
        assert f"| {version} |" in zeile, f"NOTICE.md: {name} {version}"


def test_anleitung_deckt_ausprobieren_entfernen_sicherung_und_proxy_ab():
    for name in ("README.md", "README.de.md"):
        t = (WURZEL / name).read_text(encoding="utf-8")
        for stueck in ("tools/muster_server.py --port 8791", "docker compose down -v",
                       "/ziel/lotwise-backup-$(date +%F).tar.gz", "/quelle/lotwise-backup-2026-12-16.tar.gz"):
            assert stueck in t, (name, stueck)
        assert t.index("--port 8791") < t.index("docker compose up -d")               # ausprobieren kommt vor dem Einrichten
    proxy = (WURZEL / "docs" / "anmeldung.md").read_text(encoding="utf-8")
    assert all(x in proxy for x in ("client_max_body_size 50m;", "listen 443 ssl;", "docker network inspect"))
    meldungen = (WURZEL / "docs" / "meldungen.md").read_text(encoding="utf-8")
    assert meldungen.index("## Kurzanleitung") < meldungen.index("## Anlass und Empfänger")


def test_anleitung_sagt_dass_lokale_konten_keinen_zweiten_faktor_haben():
    anker = "docs/anmeldung.md#aus-dem-internet-erreichbar-dann-mit-zweitem-faktor"
    de, en = ((WURZEL / n).read_text(encoding="utf-8") for n in ("README.de.md", "README.md"))
    assert anker in de and "nur ein Passwort, keinen zweiten Faktor" in de and anker in en and "no second factor" in en
    doc = (WURZEL / "docs" / "anmeldung.md").read_text(encoding="utf-8")
    teil = doc.split("## Aus dem Internet erreichbar? Dann mit zweitem Faktor", 1)[1].split("\n## ", 1)[0]
    assert "nur ein Passwort" in teil and "die Anmeldung mit Passwort abschalten" in teil
