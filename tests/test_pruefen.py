import pruefen


def test_node_wird_uebersprungen_ohne_js_tests(tmp_path):
    assert pruefen.js_tests_vorhanden(tmp_path) is False
    (tmp_path / "tests" / "js").mkdir(parents=True)
    (tmp_path / "tests" / "js" / "a.test.js").write_text("")
    assert pruefen.js_tests_vorhanden(tmp_path) is True


def test_schritte_ergebnis_zeile():
    assert pruefen.ergebnis([("pytest", 0), ("node", 0)]) == (0, "OK: pytest, node")
    assert pruefen.ergebnis([("pytest", 1), ("node", 0)]) == (1, "FEHLER: pytest")


def test_jeder_test_laeuft_genau_einmal_was_misst_allein():
    """Erst alles parallel außer der Gruppe „messung“, dann genau diese Gruppe nacheinander."""
    schritte = dict(pruefen.pytest_schritte())
    parallel, messung = schritte["pytest"], schritte["messung"]
    assert parallel[parallel.index("-m", 3) + 1] == "not messung" and parallel[parallel.index("-n") + 1] == "auto"
    assert messung[messung.index("-m", 3) + 1] == "messung" and "-n" not in messung


def test_bytecode_der_tests_wird_aufgehoben(monkeypatch):
    """Ohne ihn übersetzt jeder Arbeiter alle Testdateien neu (rund 40 Sekunden Rechenzeit je Arbeiter)."""
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    assert "PYTHONDONTWRITEBYTECODE" not in pruefen.umgebung()
