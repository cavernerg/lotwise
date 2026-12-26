

def test_maskierung_trifft_keine_isin():
    from lotwise.einlesen.depots import ohne_nummern
    assert ohne_nummern("Papier ZZG412508366 im Depot 999/9999999 01") == "Papier ZZG412508366 im Depot …01"
    assert ohne_nummern({"isin": "ZZ0450123672", "konto": "9999999 03"}) == {"isin": "ZZ0450123672", "konto": "…03"}
