"""Erweiterung für die Desktop-App (.mcpb): ein ZIP aus Manifest und einer kleinen Brücke zwischen stdio und /mcp. Die Desktop-App
bringt Node mit, auf dem Rechner ist also nichts zu installieren; die Brücke nutzt nur eingebaute Module. Vorbelegt ist die
Adresse dieses Servers, nie ein Schlüssel: den fragt die Desktop-App beim Einrichten ab und bewahrt ihn verschlüsselt auf."""
import io
import json
import re
import zipfile
from pathlib import Path

ORDNER = Path(__file__).parent
SYMBOL = Path(__file__).resolve().parents[3] / "oberflaeche" / "symbol-192.png"


def paket(basis_url: str, version: str) -> bytes:
    k = json.loads((ORDNER / "manifest.json").read_text(encoding="utf-8"))
    k["version"] = version if re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", version) else "0.0.0"      # das Format verlangt drei Zahlen
    k["user_config"]["adresse"]["default"] = basis_url.rstrip("/") + "/mcp"
    dateien = {"server/bruecke.js": (ORDNER / "bruecke.js").read_bytes()}
    if SYMBOL.is_file():
        k["icon"] = "symbol.png"
        dateien["symbol.png"] = SYMBOL.read_bytes()
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, daten in {"manifest.json": json.dumps(k, ensure_ascii=False, indent=2).encode(), **dateien}.items():
            z.writestr(zipfile.ZipInfo(name), daten, zipfile.ZIP_DEFLATED)
    return b.getvalue()
