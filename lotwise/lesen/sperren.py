"""Was der Kindprozess unter Linux nicht mehr darf, nachdem er seine Eingabe hat. Zwei Schichten, jede für sich unabhängig:

- seccomp: Der Kernel führt nur noch die Aufrufe in ERLAUBT aus (rechnen, Speicher holen, offene Pipes benutzen, sich beenden). Alles
  andere scheitert mit EPERM: Dateien öffnen, löschen oder ihre Rechte ändern, Netz, neue Prozesse, Signale, fremder Speicher.
- Landlock (ab Linux 5.13): keine Datei, dazu kein TCP (ab 6.7) und keine Signale nach außen (ab 6.12).

Beides braucht keine besonderen Rechte und gilt bis zum Ende des Prozesses. Fehlt eine Schicht, hält die andere; darüber entscheidet stand().
"""
import ctypes
import logging
import os
import sys

log = logging.getLogger("lotwise.lesen")
LANDLOCK_FASSUNG, LANDLOCK_ANLEGEN, LANDLOCK_EINSCHRAENKEN, KEINE_NEUEN_RECHTE = 1, 444, 446, 38
FILTER_SETZEN, GIBT_ES, ALLE_FAEDEN = 1, 2, 1                  # seccomp(2)
ERLAUBEN, ABLEHNEN = 0x7FFF0000, 0x00050000 | 1                # SECCOMP_RET_ALLOW; SECCOMP_RET_ERRNO mit EPERM
# Aufruf -> Nummer auf (x86_64, aarch64)
ERLAUBT = {
    "read": (0, 63), "readv": (19, 65), "write": (1, 64), "writev": (20, 66), "close": (3, 57), "fstat": (5, 80), "lseek": (8, 62),
    "mmap": (9, 222), "mprotect": (10, 226), "munmap": (11, 215), "brk": (12, 214), "mremap": (25, 216), "madvise": (28, 233),
    "rt_sigaction": (13, 134), "rt_sigprocmask": (14, 135), "rt_sigreturn": (15, 139), "sigaltstack": (131, 132),
    "futex": (202, 98), "sched_yield": (24, 124), "getpid": (39, 172), "gettid": (186, 178), "getrandom": (318, 278),
    "clock_gettime": (228, 113), "gettimeofday": (96, 169), "nanosleep": (35, 101), "clock_nanosleep": (230, 115),
    "restart_syscall": (219, 128), "exit": (60, 93), "exit_group": (231, 94)}
# Maschine -> (Spalte in ERLAUBT, Kennung der Architektur im Kernel, Nummer von seccomp)
MASCHINEN = {"x86_64": (0, 0xC000003E, 317), "aarch64": (1, 0xC00000B7, 277)}
_STAND = {}


class _Befehl(ctypes.Structure):
    _fields_ = [("code", ctypes.c_uint16), ("ja", ctypes.c_uint8), ("nein", ctypes.c_uint8), ("k", ctypes.c_uint32)]


class _Programm(ctypes.Structure):
    _fields_ = [("laenge", ctypes.c_uint16), ("befehle", ctypes.POINTER(_Befehl))]


def _libc():
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc


def _maschine():
    """None, wo die Nummern der Aufrufe nicht bekannt sind (andere Architektur, 32 Bit)."""
    return MASCHINEN.get(os.uname().machine) if sys.platform.startswith("linux") and ctypes.sizeof(ctypes.c_void_p) == 8 else None


def aufrufe(pruefen=False) -> bool:
    """Nur noch ERLAUBT. True, wenn eingeschränkt (bzw. bei pruefen: wenn der Kernel es kann)."""
    m = _maschine()
    if m is None:
        return False
    spalte, kennung, seccomp = m
    try:
        libc = _libc()
        if pruefen:
            return libc.syscall(seccomp, GIBT_ES, 0, ctypes.byref(ctypes.c_uint32(ABLEHNEN & 0xFFFF0000))) == 0
        nummern = [n[spalte] for n in ERLAUBT.values()]
        laden, gleich, ende = 0x20, 0x15, 0x06                 # Wort laden (0: Nummer, 4: Architektur), vergleichen, Antwort
        befehle = [(laden, 0, 0, 4), (gleich, 1, 0, kennung), (ende, 0, 0, ABLEHNEN), (laden, 0, 0, 0)]
        befehle += [(gleich, len(nummern) - i, 0, n) for i, n in enumerate(nummern)]
        befehle += [(ende, 0, 0, ABLEHNEN), (ende, 0, 0, ERLAUBEN)]
        programm = _Programm(len(befehle), (_Befehl * len(befehle))(*befehle))
        return (libc.prctl(KEINE_NEUEN_RECHTE, 1, 0, 0, 0) == 0
                and libc.syscall(seccomp, FILTER_SETZEN, ALLE_FAEDEN, ctypes.byref(programm)) == 0)
    except (OSError, AttributeError):
        return False


def dateien(pruefen=False) -> bool:
    """Landlock mit leerer Erlaubnis: danach kein Zugriff auf irgendeine Datei (auch nicht Löschen, Leeren, Umbenennen). True, wenn
    eingeschränkt (bzw. bei pruefen: wenn verfügbar)."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        libc = _libc()
        fassung = libc.syscall(LANDLOCK_ANLEGEN, None, 0, LANDLOCK_FASSUNG)
        if fassung < 1 or pruefen:
            return fassung >= 1
        bits = 13 + (fassung >= 2) + (fassung >= 3) + (fassung >= 5)        # alle Dateirechte der vorhandenen Fassung
        regeln = (ctypes.c_uint64 * 3)((1 << bits) - 1, 3, 3)               # Dateien; TCP; Signale und benannte Sockets nach außen
        groesse = 8 * (1 + (fassung >= 4) + (fassung >= 6))
        fd = libc.syscall(LANDLOCK_ANLEGEN, ctypes.byref(regeln), ctypes.c_size_t(groesse), 0)
        if fd < 0:
            return False
        try:
            return libc.prctl(KEINE_NEUEN_RECHTE, 1, 0, 0, 0) == 0 and libc.syscall(LANDLOCK_EINSCHRAENKEN, fd, 0) == 0
        finally:
            os.close(fd)
    except (OSError, AttributeError):
        return False


def stand() -> str | None:
    """„voll“: Der Filter der Aufrufe wirkt, er deckt für sich alles ab. „teilweise“: nur Landlock (Dateirechte ändern bleibt möglich).
    „fehlt“: nur die Grenzen für Speicher und Zeit. None: kein Linux, dort gibt es diese Sperren nicht (Entwicklung)."""
    if "stand" not in _STAND:
        _STAND["stand"] = None if not sys.platform.startswith("linux") else \
            "voll" if aufrufe(pruefen=True) else "teilweise" if dateien(pruefen=True) else "fehlt"
    return _STAND["stand"]


def melden():
    """Einmal je Start ins Log, wenn dem Leser der PDFs eine Schicht fehlt."""
    if "gemeldet" in _STAND:
        return
    _STAND["gemeldet"] = True
    s = stand()
    if s == "voll" and not dateien(pruefen=True):
        log.info("lesen landlock=fehlt (Linux ab 5.13): der Leser der PDFs bleibt ueber seccomp abgeschottet")
    elif s == "teilweise":
        log.warning("lesen schutz=teilweise grund=seccomp fehlt: der Leser der PDFs ist nur ueber Landlock abgeschottet")
    elif s == "fehlt":
        log.warning("lesen schutz=fehlt grund=weder seccomp noch Landlock: der Leser der PDFs hat nur Grenzen fuer Speicher und Zeit; "
                    "Kernel ab Linux 5.13 und das normale Sicherheitsprofil von Docker beheben das")
