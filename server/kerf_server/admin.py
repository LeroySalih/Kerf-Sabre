"""Admin command line: `kerf-admin ...` (or `python -m kerf_server.admin ...`).

Pupils and teachers are identified by ID only. Tokens are shown once, when created, and only their hash is stored.
"""
from __future__ import annotations

import argparse
import csv
import sys

from sqlalchemy import select

from .config import Settings
from .db import Database
from .models import Token
from . import services_classes as sc
from .security import PERSON_ROLES, ROLES, hash_token, issue_token
from . import services_schools as ss
from .models import DEFAULT_SCHOOL
from .services_seed import seed


def _db() -> tuple[Database, Settings]:
    s = Settings.from_env()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(s.db_url)
    db.create_all(strict=s.auth_mode != "pins")
    seed(db, s)
    return db, s


def _stored_tokens_only(cfg: Settings, role: str) -> None:
    """With DINO as the only way in (the default), only the Cutter's station token and the platform owner's token exist."""
    if cfg.auth_mode == "planner" and role in PERSON_ROLES:
        raise SystemExit(f"People sign in with DINO, so no {role} token can be made. Give them the matching role in DINO. (Only 'station' and 'platform' tokens exist.)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kerf-admin", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db", help="create the tables and load the placeholder presets and machines")
    cs = sub.add_parser("create-school", help="create a school (with an optional first admin, whose token is printed once)")
    cs.add_argument("--id", required=True, help="lower-case letters, digits and -, e.g. westfield-high")
    cs.add_argument("--group", help="its UMS school group id (schools normally appear by themselves at their staff's first sign-in)")
    cs.add_argument("--admin", help="ID of the school's first admin")
    sub.add_parser("list-schools", help="list the schools")
    t = sub.add_parser("create-token", help="issue a token for a pupil, teacher, school admin, station or the platform owner")
    t.add_argument("--role", choices=ROLES, required=True)
    t.add_argument("--id", required=True, help="pupil ID, teacher ID or station id (e.g. station-1). Never a name.")
    t.add_argument("--label", help="a note for you, e.g. 'Y9 set 2' (not a name)")
    t.add_argument("--school", default=DEFAULT_SCHOOL, help=f"the school it belongs to (default {DEFAULT_SCHOOL}; ignored for the platform role)")
    ip = sub.add_parser("import-pupils", help="issue a token for every pupil ID in a CSV (column 'pupilId' or one ID per line)")
    ip.add_argument("csv", help="CSV path, or '-' for standard input")
    ip.add_argument("--out", help="write pupilId,token to this file instead of the screen")
    cc = sub.add_parser("create-class", help="create a class that pupils log in through")
    cc.add_argument("--code", required=True, help="e.g. 9B-DT")
    cc.add_argument("--school", default=DEFAULT_SCHOOL)
    ap_ = sub.add_parser("add-pupils", help="add pupil IDs to a class and print a PIN for each new one")
    ap_.add_argument("--class", dest="class_code", required=True)
    ap_.add_argument("file", help="CSV with a 'pupilId' column, or one ID per line; '-' reads them from standard input")
    ap_.add_argument("--out", help="write pupilId,pin to this file instead of the screen")
    rp = sub.add_parser("reset-pin", help="new PIN for a pupil (clears a lockout and ends their sessions)")
    rp.add_argument("--id", required=True)
    sub.add_parser("list-tokens", help="list who holds a token (never shows the tokens)")
    r = sub.add_parser("revoke", help="revoke every token held by an ID")
    r.add_argument("--id", required=True)
    um = sub.add_parser("ums-migrate", help="move people onto UMS person_ids (dry run unless --apply; re-runnable; IDs only in the output)")
    um.add_argument("--map", required=True, help="CSV from the UMS server: person_id,dino_user_id,email_sha256[,group_id] ('-' = stdin)")
    um.add_argument("--link", action="append", default=[], metavar="SCHOOL=GROUP", help="link a Kerf school to its UMS group id (repeatable)")
    um.add_argument("--group", help="only use map rows of this UMS group id")
    um.add_argument("--pair", action="append", default=[], metavar="KERF_ID=PERSON_ID", help="move this Kerf person onto this UMS person_id (repeatable)")
    um.add_argument("--pairs", help="CSV of pairs: kerf_id,person_id")
    um.add_argument("--export-unmatched", metavar="DIR", help="write a zip of each unmatched person's work to DIR (their rows stay)")
    um.add_argument("--apply", action="store_true", help="make the changes (without it nothing is changed)")
    uc_ = sub.add_parser("ums-classes", help="link a UMS school's old Kerf groups to their UMS classes (dry run unless --apply; re-runnable)")
    uc_.add_argument("--school", required=True, help="the Kerf school (already linked to its UMS group with ums-migrate --link)")
    uc_.add_argument("--map", required=True, help="CSV from the UMS server: class_id,code,name,group_id ('-' = stdin)")
    uc_.add_argument("--pair", action="append", default=[], metavar="CODE=UMS_CLASS_ID", help="link this Kerf group to this UMS class (repeatable)")
    uc_.add_argument("--apply", action="store_true", help="make the changes (without it nothing is changed)")
    dc = sub.add_parser("drop-copies", help="delete Kerf's copies of people, names and memberships once every school is in UMS (dry run unless --apply)")
    dc.add_argument("--apply", action="store_true", help="delete (without it only the counts are printed)")
    dq = sub.add_parser("demo-queue", help="put made-up files in each school's queue (a preview or development server only; never live)")
    dq.add_argument("--school", help="only this school (default: every school)")
    dp = sub.add_parser("delete-person", help="delete everything Kerf holds for a UMS person_id, after UMS deleted them (dry run unless --apply)")
    dp.add_argument("person_id")
    dp.add_argument("--apply", action="store_true", help="delete (without it only the counts are printed)")
    ds = sub.add_parser("delete-school", help="delete the whole Kerf school linked to a UMS group_id, after UMS deleted it (dry run unless --apply)")
    ds.add_argument("group_id", nargs="?", help="the UMS group_id the school is linked to")
    ds.add_argument("--school", help="instead: the Kerf school ID of a school that was never linked to UMS (e.g. a test sign-up)")
    ds.add_argument("--apply", action="store_true", help="delete (without it only the counts are printed)")
    args = ap.parse_args(argv)

    db, cfg = _db()
    if args.cmd == "init-db":
        print("Database ready.")
    elif args.cmd == "create-school":
        with db.session() as s_:
            school = ss.create_school(s_, args.id, args.group)
        print(f"Created school {school.id}.", file=sys.stderr)
        if args.admin:
            _stored_tokens_only(cfg, "admin")
            print(ss.add_staff(db, school.id, "admin", args.admin, "first admin"))
    elif args.cmd == "list-schools":
        with db.session() as s_:
            for row in ss.list_schools(s_):
                print(f"{row['id']:20} {row['umsGroupId'] or '(not linked to UMS)'}")
    elif args.cmd == "create-token":
        _stored_tokens_only(cfg, args.role)
        print(issue_token(db, args.role, args.id, args.label, args.school))
    elif args.cmd == "import-pupils":
        _stored_tokens_only(cfg, "pupil")
        with (sys.stdin if args.csv == "-" else open(args.csv, newline="")) as f:
            rows = [r for r in csv.reader(f) if r]
        if rows and rows[0] and rows[0][0].strip().lower() in ("pupilid", "pupil_id", "id"):
            rows = rows[1:]
        out = open(args.out, "w", newline="") if args.out else sys.stdout
        w = csv.writer(out)
        w.writerow(["pupilId", "token"])
        for row in rows:
            w.writerow([row[0].strip(), issue_token(db, "pupil", row[0].strip())])
        if args.out:
            out.close()
            print(f"Wrote {len(rows)} tokens to {args.out}. Hand them out, then delete the file.")
    elif args.cmd == "create-class":
        with db.session() as s_:
            c = sc.create_class(s_, args.code, None, school=args.school)
            print(f"Created class {c.code}.")
    elif args.cmd == "add-pupils":
        with (sys.stdin if args.file == "-" else open(args.file, newline="")) as f:
            rows = [r for r in csv.reader(f) if r]
        if rows and rows[0] and rows[0][0].strip().lower() in ("pupilid", "pupil_id", "id"):
            rows = rows[1:]
        with db.session() as s_:
            res = sc.add_pupils(s_, args.class_code, [r[0] for r in rows])
        out = open(args.out, "w", newline="") if args.out else sys.stdout
        w = csv.writer(out)
        w.writerow(["pupilId", "pin"])
        for c in res["created"]:
            w.writerow([c["pupilId"], c["pin"]])
        if args.out:
            out.close()
        print(f"{len(res['created'])} added, {len(res['existing'])} already in the class, {len(res['conflicts'])} belong to another class{' ' + str(res['conflicts']) if res['conflicts'] else ''}."
              + (f" PINs written to {args.out}: hand them out, then delete the file." if args.out else ""), file=sys.stderr)
    elif args.cmd == "reset-pin":
        _stored_tokens_only(cfg, "pupil")
        with db.session() as s_:
            print(sc.reset_pin(s_, args.id))
    elif args.cmd == "list-tokens":
        with db.session() as s:
            for tok in s.scalars(select(Token).order_by(Token.role, Token.subject_id)):
                print(f"{tok.role:8} {tok.school_id or '-':12} {tok.subject_id:24} {'REVOKED' if tok.revoked else 'active':8} {tok.label or ''}")
    elif args.cmd == "revoke":
        with db.session() as s:
            n = 0
            for tok in s.scalars(select(Token).where(Token.subject_id == args.id, Token.revoked.is_(False))):
                tok.revoked = True
                n += 1
        print(f"Revoked {n} token(s) for {args.id}.")
    elif args.cmd == "ums-migrate":
        from . import ums_migrate as um_

        links = []
        for item in args.link:
            school, _, group = item.partition("=")
            if not school or not group:
                raise SystemExit("--link is SCHOOL=GROUP, e.g. --link main=0b7c...")
            links.append((school.strip(), group.strip().lower()))
        pairs: dict[str, str] = {}
        if args.pairs:
            with open(args.pairs, newline="") as f:
                pairs.update(um_.read_pairs(f))
        for item in args.pair:
            kid, _, pid = item.partition("=")
            if not kid.strip() or not pid.strip():
                raise SystemExit("--pair is KERF_ID=PERSON_ID, e.g. --pair P001=0b7c...")
            pairs[kid.strip()] = pid.strip().lower()
        with (sys.stdin if args.map == "-" else open(args.map, newline="")) as f:
            m = um_.read_map(f, args.group)
        um_.run(db, m, links, apply=args.apply, pairs=pairs, export_dir=args.export_unmatched)
    elif args.cmd == "ums-classes":
        from . import ums_classes as ucl

        pairs = []
        for item in args.pair:
            code, _, cid = item.partition("=")
            if not code or not cid:
                raise SystemExit("--pair is CODE=UMS_CLASS_ID, e.g. --pair 9B=0b7c...")
            pairs.append((code, cid))
        with (sys.stdin if args.map == "-" else open(args.map, newline="")) as f:
            ucl.run(db, args.school, f, pairs, apply=args.apply)
    elif args.cmd == "drop-copies":
        from . import drop_copies

        drop_copies.run(db, apply=args.apply)
    elif args.cmd == "demo-queue":
        from .demo_queue import fill

        for school, n in fill(db, cfg, args.school).items():
            print(f"{school}: {n} demo file(s) added" if n else f"{school}: nothing added (it already has demo files waiting, or no laser or material)")
    elif args.cmd in ("delete-person", "delete-school"):
        from . import services_exports as ex
        from .errors import ApiError

        try:
            with db.session() as s:
                counts = ex.delete_person(s, args.person_id, args.apply) if args.cmd == "delete-person" else ex.delete_school(s, args.group_id, args.apply, school_id=args.school)
        except ApiError as e:
            raise SystemExit(e.message) from None
        print(("Deleted: " if args.apply else "Dry run (nothing deleted; add --apply): ") + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
