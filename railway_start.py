"""Container entry point for Railway.

1. Reads PORT (Railway injects it).
2. Prepares the ledger folder on the volume without overwriting anything.
3. Drops root to UID/GID 10001 before serving.
4. Runs one server process (one worker) on 0.0.0.0:PORT.

Refuses to start if the login variables are missing or weak.
"""

from __future__ import annotations

import logging
import os
import sys

import provider_config as cfg

APP_UID = 10001
APP_GID = 10001

log = logging.getLogger("railway_start")


def read_port(env=None) -> int:
    env = os.environ if env is None else env
    raw = env.get("PORT", "8080")
    try:
        port = int(raw)
    except ValueError:
        raise SystemExit("PORT is not a number") from None
    if not 1 <= port <= 65535:
        raise SystemExit("PORT is out of range")
    return port


def init_volume(uid: int = APP_UID, gid: int = APP_GID, *, chown=os.chown,
                is_root: bool | None = None) -> str:
    """Create the ledger folder if needed. Never replaces an existing ledger.
    Returns a short status word for the log."""
    d = cfg.data_dir()
    if d is None:
        return "no-volume"
    is_root = (os.geteuid() == 0) if is_root is None else is_root
    d.mkdir(parents=True, exist_ok=True)
    if is_root:
        chown(d, uid, gid)
        ledger = d / cfg.LEDGER_FILENAME
        if ledger.exists():
            chown(ledger, uid, gid)
    return "ready"


def drop_privileges(uid: int = APP_UID, gid: int = APP_GID, *, osmod=os) -> bool:
    """Switch from root to the app user. Returns True if a switch happened."""
    if osmod.geteuid() != 0:
        return False
    osmod.setgroups([])
    osmod.setgid(gid)
    osmod.setuid(uid)
    if osmod.geteuid() == 0 or osmod.getuid() == 0:
        raise SystemExit("Could not drop root privileges")
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        stream=sys.stdout)
    port = read_port()

    # Check login settings before anything else so a bad config fails fast.
    import railway_app
    try:
        railway_app.load_settings()
    except railway_app.ConfigError as e:
        raise SystemExit(f"Refusing to start: {e}") from None

    log.info("volume: %s", init_volume())
    if drop_privileges():
        log.info("running as uid %s", os.getuid())

    import server
    app = railway_app.build_app()
    st = app.lookup.status()
    log.info("live lookup available: %s", st["lookup_available"])
    httpd = server.serve(app, "0.0.0.0", port)
    log.info("listening on port %s", port)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
