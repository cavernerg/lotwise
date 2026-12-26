"""Simulation (tools/einlesen_simulation.py) klein als Test: 0 falsche Verknüpfungen, 0 stille Doppelte."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import einlesen_simulation as sim  # noqa: E402


def test_simulation_ohne_falsche_und_stille_doppelte():
    summe = sim.simulation(laeufe=2, belege=30, seed=7)
    for s, z in summe.items():
        assert z["falsch"] == 0 and z["still_doppelt"] == 0, (s, z)
        assert z["richtig"] + z["zwilling"] + z["neu_richtig"] + z["rueckfrage"] == z["belege"]
    assert summe["alle"]["richtig"] > 0 and summe["jede_zweite"]["neu_richtig"] > 0
