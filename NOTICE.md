# Notice / Hinweis

Lotwise is licensed under the GNU Affero General Public License, version 3 (see `LICENSE`).
The main reason is PyMuPDF: it is licensed under the AGPL-3.0 (or a commercial licence from Artifex), and an application
that uses it may only be distributed under the AGPL. If you run a modified Lotwise for other people over a network,
section 13 of the AGPL requires you to offer them your source code; set `LOTWISE_QUELLCODE_URL` to where it is.

Lotwise steht unter der GNU Affero General Public License, Version 3 (siehe `LICENSE`). Grund ist vor allem PyMuPDF:
es steht unter AGPL-3.0 (oder einer kaufbaren Lizenz von Artifex), eine App, die es nutzt, darf nur unter AGPL
weitergegeben werden. Betreibst du ein verändertes Lotwise für andere übers Netz, musst du ihnen nach Abschnitt 13 der
AGPL deinen Quellcode anbieten; trage die Adresse in `LOTWISE_QUELLCODE_URL` ein.

## Runtime dependencies / Laufzeit-Abhängigkeiten

Versions as pinned in `betrieb/requirements.txt`; licences read from the metadata of the installed packages.
The full licence texts ship with each package (`*.dist-info/licenses/` in the image under
`/usr/local/lib/python3.13/site-packages/`).

| Package | Version | Licence |
|---|---|---|
| PyMuPDF (includes MuPDF by Artifex) | 2.2 | AGPL-3.0 or Artifex commercial licence |
| FastAPI | 0.168.1 | MIT |
| Starlette | 1.10.0 | BSD-3-Clause |
| Uvicorn | 0.57.0 | BSD-3-Clause |
| python-multipart | 0.0.34 | Apache-2.0 |
| Pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| annotated-types | 0.8.0 | MIT |
| annotated-doc | 0.0.7 | MIT |
| AnyIO | 4.16.0 | MIT |
| h11 | 0.16.0 | MIT |
| idna | 3.22 | BSD-3-Clause |
| click | 8.5.1 | BSD-3-Clause |
| opentelemetry-api | 1.46.1 | Apache-2.0 |
| Apprise | 2.4.0 | BSD-2-Clause |
| Requests | 2.34.2 | Apache-2.0 |
| OAuthLib | 4.0.1 | BSD-3-Clause |
| requests-oauthlib | 2.0.0 | ISC |
| urllib3 | 2.8.1 | MIT |
| charset-normalizer | 3.5.3 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| Markdown | 3.11.4 | BSD-3-Clause |
| tzdata (Windows only, not in the image) | 2026.6 | Apache-2.0 |
| mcp (MCP Python SDK) | 2.4.0 | MIT |
| mcp-types | 2.4.0 | MIT |
| HTTPX2 (httpx2) | 2.18.1 | BSD-3-Clause |
| httpcore2 | 2.18.1 | BSD-3-Clause |
| httpx2-jsfetch (Emscripten only, not in the image) | 1.0 | BSD-3-Clause |
| sse-starlette | 4.0.1 | BSD-3-Clause |
| truststore | 0.10.5 | MIT |
| jsonschema | 4.26.0 | MIT |
| jsonschema-specifications | 2025.9.1 | MIT |
| referencing | 0.37.0 | MIT |
| rpds-py | 2026.9.1 | MIT |
| attrs | 26.1.0 | MIT |
| PyJWT | 2.15.1 | MIT |
| cryptography | 51.0.1 | Apache-2.0 or BSD-3-Clause |
| cffi | 2.1.1 | MIT-0 |
| pycparser | 3.12 | BSD-3-Clause |
| pywin32 (Windows only, not in the image) | 312 | PSF-2.0 |

The container image is based on the official `python:3.13-slim` image (Python: PSF-2.0; Debian packages under their
own licences, listed in `/usr/share/doc/*/copyright` inside the image).

Development and test tools (pytest, pytest-xdist, Hypothesis, HTTPX, Playwright, fontTools) are not part of the image.
