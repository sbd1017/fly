"""Admin commands: ``python -m fly.cli <command>``.

  set-phrase            set the entrance phrase (typed at a hidden prompt; ends all sessions)
  backup [--keep N]     consistent SQLite copy into var/backups (0600)
  export-json PATH      full JSON backup (what the Export page downloads)
  restore-json PATH     load a JSON backup into an EMPTY database
  check                 integrity check, foreign keys, and a Schengen summary
  seed-dev              synthetic travel history for development (refuses to run in production)
  demo-seed             made-up travel history for the public demo (FLY_DEMO=1 only, empty database only)
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

from . import auth, exports, reference, services
from .config import load_settings
from .db import Database


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="fly.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("set-phrase")
    b = sub.add_parser("backup")
    b.add_argument("--keep", type=int, default=30)
    e = sub.add_parser("export-json")
    e.add_argument("path")
    r = sub.add_parser("restore-json")
    r.add_argument("path")
    sub.add_parser("check")
    sub.add_parser("seed-dev")
    sub.add_parser("demo-seed")
    args = ap.parse_args(argv)
    s = load_settings()
    db = Database(s.db_path)
    db.migrate()
    with db.tx() as conn:
        reference.sync(conn)

    if args.cmd == "set-phrase":
        p1 = getpass.getpass("New entrance phrase: ")
        p2 = getpass.getpass("Again: ")
        if p1 != p2:
            sys.exit("The two phrases differ; nothing changed.")
        auth.write_phrase_hash(s.phrase_file, p1)
        n = auth.Sessions(db, s.session_idle_minutes, s.session_absolute_hours).end_all()
        print(f"Phrase set. {n} session(s) ended.")
    elif args.cmd == "backup":
        s.backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = s.backup_dir / f"fly-{stamp}.sqlite3"
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        src = sqlite3.connect(s.db_path)
        out = sqlite3.connect(dest)
        with out:
            src.backup(out)
        out.close()
        src.close()
        ok = sqlite3.connect(dest).execute("PRAGMA integrity_check").fetchone()[0]
        old = sorted(s.backup_dir.glob("fly-*.sqlite3"))[:-args.keep] if args.keep > 0 else []
        for p in old:
            p.unlink()
        print(f"{dest} ({ok}); removed {len(old)} old")
    elif args.cmd == "export-json":
        with db.read() as conn:
            data = exports.dumps(exports.full_backup(conn))
        fd = os.open(args.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(data)
        print(f"Wrote {args.path}")
    elif args.cmd == "restore-json":
        backup = json.load(open(args.path))
        with db.tx() as conn:
            counts = exports.restore(conn, backup)
        print(json.dumps(counts))
    elif args.cmd == "check":
        with db.read() as conn:
            print("integrity:", conn.execute("PRAGMA integrity_check").fetchone()[0])
            print("foreign keys:", len(conn.execute("PRAGMA foreign_key_check").fetchall()), "problems")
            summ = services.schengen_summary(conn)
            print(json.dumps({k: summ[k] for k in ("today", "used_low", "used_high", "inside", "confidence")}))
    elif args.cmd == "seed-dev":
        if s.is_production:
            sys.exit("seed-dev refuses to run in production")
        from .seed import seed
        with db.tx() as conn:
            if conn.execute("SELECT count(*) FROM segments").fetchone()[0]:
                sys.exit("The database already has journeys; use a fresh FLY_DATA_DIR")
            n = seed(conn)
        print(f"Seeded {n} synthetic journeys")
    elif args.cmd == "demo-seed":
        if not s.demo:
            sys.exit("demo-seed runs only with FLY_DEMO=1")
        from .demo import seed
        with db.tx() as conn:
            if conn.execute("SELECT count(*) FROM segments").fetchone()[0] or services.setting(conn, "data_origin"):
                sys.exit("The database isn't empty; demo-seed needs a fresh FLY_DATA_DIR")
            n = seed(conn)
        print(f"Seeded {n} demo journeys")


if __name__ == "__main__":
    main()
