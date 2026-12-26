"""Ein Log-Filter für alles: App, uvicorn, starlette, Warnungen, Thread-Ausnahmen.

Erlaubt: Arbeit, Zustand, Anzahl, Dauer, Kennnummer, Fehlerklasse. Nie Werte, str(e) oder Traceback.
- Ausnahmen: nur die Klasse wird angehängt, exc_info/stack_info fallen weg.
- Fremde Logger (alles außer lotwise.*): nur bekannte, wertfreie Meldungen von uvicorn; sonst bleibt nur
  „Meldung unterdrückt“ mit Logger-Namen und Fehlerklasse. Zugriffslog (Pfade mit ISIN) fällt ganz weg.
- lotwise.*: die Meldung kommt aus unserem Code; die Regel oben gilt für ihre Argumente."""
import logging
import sys
import threading

ERLAUBT_FREMD = ("Started server process [%d]", "Finished server process [%d]", "Waiting for application startup.",
                 "Application startup complete.", "Waiting for application shutdown.", "Application shutdown complete.",
                 "Shutting down", "Uvicorn running on %s://%s:%d (Press CTRL+C to quit)", "Application startup failed. Exiting.")
FREMDE = ("uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi", "starlette", "fastapi", "asyncio", "py.warnings",
          "multipart", "python_multipart")
FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class Filter(logging.Filter):
    def filter(self, r):
        if r.name.startswith("uvicorn.access"):
            return False
        klasse = r.exc_info[0].__name__ if r.exc_info and r.exc_info[0] else None
        r.exc_info, r.exc_text, r.stack_info = None, None, None
        if not (r.name == "lotwise" or r.name.startswith("lotwise.")):
            if r.msg not in ERLAUBT_FREMD:
                r.msg, r.args = "Meldung unterdrückt", None
        if klasse:
            r.msg, r.args = f"{r.getMessage()} klasse={klasse}", None
        return True


def einrichten(stream=None, stufe=logging.INFO):
    """Ein Handler an der Wurzel mit Filter; alle bekannten Logger geben nur dorthin ab. Mehrfach aufrufbar."""
    wurzel = logging.getLogger()
    for h in [h for h in wurzel.handlers if getattr(h, "lotwise", False)]:
        wurzel.removeHandler(h)
    h = logging.StreamHandler(stream or sys.stderr)
    h.lotwise = True
    h.addFilter(Filter())
    h.setFormatter(logging.Formatter(FORMAT))
    wurzel.addHandler(h)
    wurzel.setLevel(stufe)
    for name in FREMDE:
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    logging.captureWarnings(True)
    log = logging.getLogger("lotwise")
    sys.excepthook = lambda typ, wert, tb: log.error("unbehandelt klasse=%s", typ.__name__)
    threading.excepthook = lambda a: log.error("unbehandelt im Thread klasse=%s", a.exc_type.__name__)
    return h
