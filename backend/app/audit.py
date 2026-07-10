"""Append-only audit trail.

DynamoDB is the active backend (see store.py).
"""
from . import store

# Disabled for now (only assemblies/versions tables are created; the audit
# table isn't). Calls become no-ops so the unconditional audit.record(...)
# calls sprinkled through main.py don't blow up on a missing table. Re-enable
# by swapping these back in once the audit table is created again (see the
# commented AUDIT_TABLE ensure() in store.py's init_db()).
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
