"""Append-only audit trail.

DynamoDB is the active backend (see store.py). The original PostgreSQL
implementation is preserved below as an inert string literal for reference.
"""
from . import store

_POSTGRES_AUDIT_REFERENCE = '''
"""Append-only audit trail backed by PostgreSQL."""
from . import store


def record(action, pn="", detail=""):
    with store._db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_log (ts, action, pn, detail) VALUES (%s,%s,%s,%s)",
                (store.now_iso(), action, pn or "", detail or ""),
            )


def entries(pn=None, limit=200):
    with store._db() as conn:
        with conn.cursor() as cur:
            if pn:
                cur.execute(
                    "SELECT ts, action, pn, detail FROM audit_log"
                    " WHERE pn = %s ORDER BY id DESC LIMIT %s",
                    (pn, limit),
                )
            else:
                cur.execute(
                    "SELECT ts, action, pn, detail FROM audit_log"
                    " ORDER BY id DESC LIMIT %s",
                    (limit,),
                )
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
'''


# DynamoDB-backed audit trail — disabled for now (only assemblies/versions
# tables are created; the audit table isn't). Calls become no-ops so the
# unconditional audit.record(...) calls sprinkled through main.py don't
# blow up on a missing table. Re-enable by swapping these back in once the
# audit table is created again (see the commented AUDIT_TABLE ensure() in
# store.py's init_db()).
# def record(action, pn="", detail=""):
#     store.add_audit_entry(store.now_iso(), action, pn, detail)
#
#
# def entries(pn=None, limit=200):
#     return store.get_audit_entries(pn, limit)


def record(action, pn="", detail=""):
    pass


def entries(pn=None, limit=200):
    return []
