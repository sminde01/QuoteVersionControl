"""Storage backend for QuoteVault.

DynamoDB + S3 is the active backend for now. The original PostgreSQL
implementation is preserved below as an inert string literal (not executed)
so it can be restored later — see _POSTGRES_STORE_REFERENCE.
"""
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional, List

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from . import s3_store

# ── Disabled: PostgreSQL implementation (kept for reference / easy restore) ──
_POSTGRES_STORE_REFERENCE = '''
"""PostgreSQL-backed store with delta compression.

V1 and every SNAPSHOT_EVERY-th version are stored as full snapshots.
All other versions store only the delta (added / removed / changed rows).
Reconstruction replays deltas forward from the nearest snapshot — O(delta size),
not O(full sheet size).
"""
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional, List

from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

from . import s3_store

_pool: Optional[ThreadedConnectionPool] = None
SNAPSHOT_EVERY = 10  # take a full snapshot every N versions


def _get_pool() -> ThreadedConnectionPool:
    global _pool
    if _pool is None:
        url = os.environ.get("DATABASE_URL", "postgresql://localhost/quotevault")
        _pool = ThreadedConnectionPool(1, 10, url)
    return _pool


@contextmanager
def _db():
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db():
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS assemblies (
                    pn         TEXT PRIMARY KEY,
                    name       TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    part_col   TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS versions (
                    id          SERIAL PRIMARY KEY,
                    pn          TEXT NOT NULL REFERENCES assemblies(pn),
                    v           INTEGER NOT NULL,
                    label       TEXT,
                    date        TEXT NOT NULL,
                    file_name   TEXT,
                    headers     JSONB NOT NULL,
                    part_col    TEXT,
                    row_count   INTEGER NOT NULL DEFAULT 0,
                    is_snapshot BOOLEAN NOT NULL DEFAULT TRUE,
                    rows        JSONB NOT NULL,
                    UNIQUE(pn, v)
                )
            """)
            # Migrations so existing tables gain the new columns safely
            cur.execute(
                "ALTER TABLE versions ADD COLUMN IF NOT EXISTS "
                "row_count INTEGER NOT NULL DEFAULT 0"
            )
            cur.execute(
                "ALTER TABLE versions ADD COLUMN IF NOT EXISTS "
                "is_snapshot BOOLEAN NOT NULL DEFAULT TRUE"
            )
            cur.execute(
                "ALTER TABLE versions ADD COLUMN IF NOT EXISTS "
                "raw_file BYTEA"
            )
            cur.execute(
                "ALTER TABLE versions ADD COLUMN IF NOT EXISTS "
                "content_hash TEXT"
            )
            cur.execute(
                "ALTER TABLE versions ADD COLUMN IF NOT EXISTS "
                "s3_key TEXT"
            )
            # Backfill row_count for existing full-snapshot rows
            cur.execute("""
                UPDATE versions
                SET row_count = jsonb_array_length(rows)
                WHERE row_count = 0 AND is_snapshot = TRUE
                  AND jsonb_typeof(rows) = 'array'
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS boms (
                    pn          TEXT PRIMARY KEY REFERENCES assemblies(pn),
                    headers     JSONB NOT NULL,
                    part_col    TEXT,
                    rows        JSONB NOT NULL,
                    file_name   TEXT,
                    uploaded_at TEXT NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS all_bom_dataset (
                    id          INTEGER PRIMARY KEY DEFAULT 1,
                    headers     JSONB NOT NULL,
                    rows        JSONB NOT NULL,
                    file_name   TEXT,
                    row_count   INTEGER NOT NULL DEFAULT 0,
                    uploaded_at TEXT NOT NULL,
                    CONSTRAINT all_bom_singleton CHECK (id = 1)
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS audit_log (
                    id      SERIAL PRIMARY KEY,
                    ts      TEXT NOT NULL,
                    action  TEXT NOT NULL,
                    pn      TEXT,
                    detail  TEXT
                )
            """)


# ── Delta helpers ─────────────────────────────────────────────────────────────

def _compute_delta(prev_rows: list, new_rows: list) -> dict:
    """Return the minimal delta needed to go from prev_rows to new_rows.

    Keyed rows (non-empty _key) are diffed by identity.
    Keyless rows (empty _key) have no stable id, so we always store the full
    current set of them in 'keyless'.

    Delta format:
        added   – new rows whose _key did not exist in prev
        removed – list of _key values present in prev but not in new
        changed – list of {_key, cells} where cells contains ONLY the cells
                  whose value changed (patch, not full row)
        keyless – full current list of rows with empty _key
    """
    prev_keyed = {r["_key"]: r["cells"] for r in prev_rows if r["_key"]}
    new_keyed  = {r["_key"]: r          for r in new_rows  if r["_key"]}
    new_keyless = [r for r in new_rows if not r["_key"]]

    added   = [r for k, r in new_keyed.items() if k not in prev_keyed]
    removed = [k for k in prev_keyed if k not in new_keyed]
    changed = []
    for key, r in new_keyed.items():
        if key in prev_keyed and r["cells"] != prev_keyed[key]:
            diff_cells = {k: v for k, v in r["cells"].items()
                          if prev_keyed[key].get(k) != v}
            if diff_cells:
                changed.append({"_key": key, "cells": diff_cells})

    return {"added": added, "removed": removed,
            "changed": changed, "keyless": new_keyless}


def _apply_delta(base_rows: list, delta: dict) -> list:
    """Reconstruct a full row list by applying delta to base_rows."""
    keyed = {r["_key"]: dict(r) for r in base_rows if r["_key"]}

    for key in delta.get("removed", []):
        keyed.pop(key, None)

    for r in delta.get("added", []):
        keyed[r["_key"]] = dict(r)

    for change in delta.get("changed", []):
        key = change["_key"]
        if key in keyed:
            merged = {**keyed[key]["cells"], **change["cells"]}
            keyed[key] = {**keyed[key], "cells": merged}

    return list(keyed.values()) + delta.get("keyless", [])


def _reconstruct_rows(conn, pn: str, v: int) -> list:
    """Return the full rows list for version v, replaying deltas as needed.

    Loads the chain [nearest_snapshot .. v] in DESC order, finds the snapshot,
    then applies deltas forward in ascending order.
    """
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT v, is_snapshot, rows FROM versions"
            " WHERE pn = %s AND v <= %s ORDER BY v DESC",
            (pn, v),
        )
        chain = [dict(r) for r in cur.fetchall()]

    snap_idx = next((i for i, r in enumerate(chain) if r["is_snapshot"]), None)
    if snap_idx is None:
        raise ValueError(f"No snapshot found for {pn} at or before V{v}")

    rows = chain[snap_idx]["rows"]
    # chain is DESC; slice [0..snap_idx) are the deltas; reverse → ascending
    for delta_row in reversed(chain[:snap_idx]):
        rows = _apply_delta(rows, delta_row["rows"])
    return rows


# ── Assembly CRUD ─────────────────────────────────────────────────────────────

def create_assembly(pn: str, name: str) -> bool:
    pn = pn.strip()
    if not pn:
        return False
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO assemblies (pn, name, created_at) VALUES (%s, %s, %s)"
                " ON CONFLICT DO NOTHING RETURNING pn",
                (pn, name.strip() or "(unnamed)", now_iso()),
            )
            return cur.fetchone() is not None


def get_assembly(pn: str) -> Optional[dict]:
    with _db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM assemblies WHERE pn = %s", (pn,))
            a = cur.fetchone()
            if not a:
                return None
            a = dict(a)
            cur.execute(
                "SELECT v, label, date, file_name, headers, part_col, row_count"
                " FROM versions WHERE pn = %s ORDER BY v",
                (pn,),
            )
            a["versions"] = [dict(r) for r in cur.fetchall()]
    return a


def list_assemblies() -> List[dict]:
    with _db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT a.pn, a.name, a.created_at, a.part_col,
                       COUNT(v.id)   AS version_count,
                       MAX(v.v)      AS latest_version,
                       MAX(v.date)   AS latest_date
                FROM assemblies a
                LEFT JOIN versions v ON v.pn = a.pn
                GROUP BY a.pn, a.name, a.created_at, a.part_col
                ORDER BY a.created_at DESC
            """)
            return [dict(r) for r in cur.fetchall()]


def get_version_file(pn: str, v: int) -> Optional[bytes]:
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT s3_key, raw_file FROM versions WHERE pn = %s AND v = %s", (pn, v)
            )
            row = cur.fetchone()
            if not row:
                return None
            s3_key, raw_file = row
            if s3_key:
                return s3_store.get_version_file(s3_key)
            # Legacy rows uploaded before S3 storage was added
            return bytes(raw_file) if raw_file is not None else None


def get_version_file_url(pn: str, v: int) -> Optional[str]:
    """Presigned S3 URL for direct download, or None for legacy DB-stored files."""
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT s3_key, file_name FROM versions WHERE pn = %s AND v = %s", (pn, v)
            )
            row = cur.fetchone()
            if not row or not row[0]:
                return None
            s3_key, file_name = row
            return s3_store.get_presigned_url(s3_key, file_name or f"{pn}_v{v}.bin")


def _content_hash(headers: list, rows: list) -> str:
    payload = json.dumps({"headers": headers, "rows": rows}, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def add_version(pn, label, file_name, headers, part_col, rows, file_bytes=None) -> Optional[int]:
    new_hash = _content_hash(headers, rows)
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MAX(v), 0), "
                "(SELECT content_hash FROM versions WHERE pn = %s ORDER BY v DESC LIMIT 1) "
                "FROM versions WHERE pn = %s",
                (pn, pn),
            )
            row = cur.fetchone()
            v = row[0] + 1
            latest_hash = row[1]

            if latest_hash == new_hash:
                raise ValueError("Duplicate: this file's content is identical to the latest version")

            label = label or ("Initial upload" if v == 1 else "Updated quote")

            is_snapshot = (v == 1) or (v % SNAPSHOT_EVERY == 0)

            if is_snapshot:
                data = rows
            else:
                prev_rows = _reconstruct_rows(conn, pn, v - 1)
                data = _compute_delta(prev_rows, rows)

            s3_key = (s3_store.put_version_file(pn, v, file_name, file_bytes)
                      if file_bytes is not None else None)

            cur.execute(
                "INSERT INTO versions"
                " (pn, v, label, date, file_name, headers, part_col,"
                "  row_count, is_snapshot, rows, s3_key, content_hash)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (pn, v, label, now_iso(), file_name,
                 json.dumps(headers), part_col,
                 len(rows), is_snapshot, json.dumps(data),
                 s3_key, new_hash),
            )
            cur.execute(
                "UPDATE assemblies SET part_col = %s WHERE pn = %s AND part_col IS NULL",
                (part_col, pn),
            )
    return v


def delete_version(pn: str, v: int) -> None:
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT MAX(v) FROM versions WHERE pn = %s", (pn,))
            max_v = cur.fetchone()[0]
            if max_v is None:
                raise ValueError("No versions exist")
            if v != max_v:
                raise ValueError(
                    f"Only the latest version (V{max_v}) can be deleted to preserve history"
                )
            cur.execute("DELETE FROM versions WHERE pn = %s AND v = %s", (pn, v))


def get_version(pn, v) -> Optional[dict]:
    with _db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT id, pn, v, label, date, file_name, headers, part_col,"
                " row_count, is_snapshot, rows"
                " FROM versions WHERE pn = %s AND v = %s",
                (pn, v),
            )
            row = cur.fetchone()
            if not row:
                return None
            row = dict(row)
        if not row["is_snapshot"]:
            row["rows"] = _reconstruct_rows(conn, pn, v)
    return row


def set_bom(pn, headers, part_col, rows, file_name):
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO boms (pn, headers, part_col, rows, file_name, uploaded_at)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (pn) DO UPDATE SET
                    headers     = EXCLUDED.headers,
                    part_col    = EXCLUDED.part_col,
                    rows        = EXCLUDED.rows,
                    file_name   = EXCLUDED.file_name,
                    uploaded_at = EXCLUDED.uploaded_at
            """, (pn, json.dumps(headers), part_col, json.dumps(rows), file_name, now_iso()))


def get_bom(pn) -> Optional[dict]:
    with _db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM boms WHERE pn = %s", (pn,))
            row = cur.fetchone()
            return dict(row) if row else None


def set_all_bom(headers, rows, file_name):
    with _db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO all_bom_dataset (id, headers, rows, file_name, row_count, uploaded_at)
                VALUES (1, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    headers     = EXCLUDED.headers,
                    rows        = EXCLUDED.rows,
                    file_name   = EXCLUDED.file_name,
                    row_count   = EXCLUDED.row_count,
                    uploaded_at = EXCLUDED.uploaded_at
            """, (json.dumps(headers), json.dumps(rows, default=str),
                  file_name, len(rows), now_iso()))


def get_all_bom() -> Optional[dict]:
    with _db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM all_bom_dataset WHERE id = 1")
            row = cur.fetchone()
            return dict(row) if row else None


def get_all_bom_status() -> Optional[dict]:
    with _db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT file_name, row_count, uploaded_at FROM all_bom_dataset WHERE id = 1"
            )
            row = cur.fetchone()
            return dict(row) if row else None


def search_parts(q: str) -> list:
    """Search only in the latest version of each assembly (current state)."""
    q_lower = q.strip().lower()
    if not q_lower:
        return []
    hits = []
    with _db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT DISTINCT ON (pn) pn, v, headers, is_snapshot, rows
                FROM versions
                ORDER BY pn, v DESC
            """)
            latest = [dict(r) for r in cur.fetchall()]

        for ver in latest:
            rows = (ver["rows"] if ver["is_snapshot"]
                    else _reconstruct_rows(conn, ver["pn"], ver["v"]))
            for r in rows:
                blob = " ".join(str(x).lower() for x in r["cells"].values())
                if q_lower in (r["_key"] or "").lower() or q_lower in blob:
                    hits.append({
                        "assembly": ver["pn"],
                        "version":  ver["v"],
                        "part":     r["_key"],
                        "cells":    r["cells"],
                        "headers":  ver["headers"],
                    })
                    if len(hits) >= 200:
                        return hits
    return hits
'''

# ── DynamoDB + S3 backend (active) ───────────────────────────────────────────
#
# Metadata (assemblies / versions / boms / all_bom_dataset / audit_log) lives
# in DynamoDB; raw uploaded files live in S3 via s3_store. Unlike the
# PostgreSQL version above, every version stores its full headers/rows JSON
# in S3 (no snapshot/delta compression) — simpler, at the cost of storing
# full data per version instead of just the diff.

TABLE_PREFIX = os.environ.get("DYNAMODB_TABLE_PREFIX", "QuoteVault")
ASSEMBLIES_TABLE = TABLE_PREFIX + "Assemblies"
VERSIONS_TABLE = TABLE_PREFIX + "Versions"
BOMS_TABLE = TABLE_PREFIX + "Boms"
ALL_BOM_TABLE = TABLE_PREFIX + "All_bom"
AUDIT_TABLE = TABLE_PREFIX + "Audit"

_resource = None


def _dynamo():
    global _resource
    if _resource is None:
        _resource = boto3.resource(
            "dynamodb",
            endpoint_url=os.environ.get("DYNAMODB_ENDPOINT_URL") or None,
            region_name=os.environ.get("AWS_REGION", "ap-south-1"),
        )
    return _resource


def _assemblies():
    return _dynamo().Table(ASSEMBLIES_TABLE)


def _versions():
    return _dynamo().Table(VERSIONS_TABLE)


def _boms():
    return _dynamo().Table(BOMS_TABLE)


def _all_bom():
    return _dynamo().Table(ALL_BOM_TABLE)


def _audit():
    return _dynamo().Table(AUDIT_TABLE)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(obj) -> str:
    return json.dumps(obj, default=str)


def _load(s, default=None):
    if s is None:
        return default
    return json.loads(s)


def init_db():
    """Create the DynamoDB tables if they don't already exist."""
    dynamo = _dynamo()
    existing = {t.name for t in dynamo.tables.all()}

    def ensure(name, key_schema, attr_defs, gsi=None):
        if name in existing:
            return
        kwargs = dict(
            TableName=name,
            KeySchema=key_schema,
            AttributeDefinitions=attr_defs,
            BillingMode="PAY_PER_REQUEST",
        )
        if gsi:
            kwargs["GlobalSecondaryIndexes"] = gsi
        table = dynamo.create_table(**kwargs)
        table.wait_until_exists()

    ensure(
        ASSEMBLIES_TABLE,
        [{"AttributeName": "pn", "KeyType": "HASH"}],
        [{"AttributeName": "pn", "AttributeType": "S"}],
    )
    ensure(
        VERSIONS_TABLE,
        [{"AttributeName": "pn", "KeyType": "HASH"},
         {"AttributeName": "v", "KeyType": "RANGE"}],
        [{"AttributeName": "pn", "AttributeType": "S"},
         {"AttributeName": "v", "AttributeType": "N"}],
    )

    # BOM validation + audit trail — disabled for now, only assemblies/versions
    # are needed. Re-enable by uncommenting these once those features return.
    # ensure(
    #     BOMS_TABLE,
    #     [{"AttributeName": "pn", "KeyType": "HASH"}],
    #     [{"AttributeName": "pn", "AttributeType": "S"}],
    # )
    # ensure(
    #     ALL_BOM_TABLE,
    #     [{"AttributeName": "id", "KeyType": "HASH"}],
    #     [{"AttributeName": "id", "AttributeType": "S"}],
    # )
    # ensure(
    #     AUDIT_TABLE,
    #     [{"AttributeName": "pk", "KeyType": "HASH"},
    #      {"AttributeName": "sk", "KeyType": "RANGE"}],
    #     [{"AttributeName": "pk", "AttributeType": "S"},
    #      {"AttributeName": "sk", "AttributeType": "S"},
    #      {"AttributeName": "pn", "AttributeType": "S"}],
    #     gsi=[{
    #         "IndexName": "pn-index",
    #         "KeySchema": [
    #             {"AttributeName": "pn", "KeyType": "HASH"},
    #             {"AttributeName": "sk", "KeyType": "RANGE"},
    #         ],
    #         "Projection": {"ProjectionType": "ALL"},
    #     }],
    # )


# ── Assembly CRUD ─────────────────────────────────────────────────────────────

def create_assembly(pn: str, name: str) -> bool:
    pn = pn.strip()
    if not pn:
        return False
    try:
        _assemblies().put_item(
            Item={"pn": pn, "name": name.strip() or "(unnamed)",
                  "created_at": now_iso(), "part_col": None},
            ConditionExpression="attribute_not_exists(pn)",
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def get_assembly(pn: str) -> Optional[dict]:
    resp = _assemblies().get_item(Key={"pn": pn})
    a = resp.get("Item")
    if not a:
        return None
    a = dict(a)
    vresp = _versions().query(KeyConditionExpression=Key("pn").eq(pn))
    versions = sorted(vresp["Items"], key=lambda r: int(r["v"]))
    a["versions"] = [
        {"v": int(r["v"]), "label": r.get("label"), "date": r.get("date"),
         "file_name": r.get("file_name"),
         "part_col": r.get("part_col"), "row_count": int(r.get("row_count", 0))}
        for r in versions
    ]
    return a


def list_assemblies() -> List[dict]:
    """latest_version/latest_date are denormalized onto the assembly item by
    add_version/delete_version, so this is a single Scan — no per-assembly
    lookup against the Versions table."""
    resp = _assemblies().scan()
    result = [
        {
            "pn": a["pn"],
            "name": a["name"],
            "created_at": a["created_at"],
            "part_col": a.get("part_col"),
            "version_count": int(a["latest_version"]) if a.get("latest_version") else 0,
            "latest_version": int(a["latest_version"]) if a.get("latest_version") else None,
            "latest_date": a.get("latest_date"),
        }
        for a in resp["Items"]
    ]
    result.sort(key=lambda r: r["created_at"], reverse=True)
    return result


def get_version_file(pn: str, v: int) -> Optional[bytes]:
    resp = _versions().get_item(Key={"pn": pn, "v": v})
    item = resp.get("Item")
    if not item:
        return None
    s3_key = item.get("s3_key")
    return s3_store.get_version_file(s3_key) if s3_key else None


def get_version_file_url(pn: str, v: int) -> Optional[str]:
    """Presigned S3 URL for direct download."""
    resp = _versions().get_item(Key={"pn": pn, "v": v})
    item = resp.get("Item")
    if not item or not item.get("s3_key"):
        return None
    return s3_store.get_presigned_url(item["s3_key"], item.get("file_name") or f"{pn}_v{v}.bin")


def _content_hash(headers: list, rows: list) -> str:
    payload = json.dumps({"headers": headers, "rows": rows}, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def add_version(pn, label, file_name, headers, part_col, rows, file_bytes=None) -> Optional[int]:
    new_hash = _content_hash(headers, rows)

    resp = _versions().query(
        KeyConditionExpression=Key("pn").eq(pn),
        ScanIndexForward=False,
        Limit=1,
    )
    latest = resp["Items"][0] if resp["Items"] else None
    if latest and latest.get("content_hash") == new_hash:
        raise ValueError("Duplicate: this file's content is identical to the latest version")

    v = (int(latest["v"]) if latest else 0) + 1
    label = label or ("Initial upload" if v == 1 else "Updated quote")

    date = now_iso()
    # Full headers/rows JSON goes to S3, not inline in the DynamoDB item —
    # keeps the item well under the 400KB DynamoDB item-size limit no matter
    # how large a quote/BOM sheet is.
    data_s3_key = s3_store.put_version_data(pn, v, {"headers": headers, "rows": rows})
    s3_key = (s3_store.put_version_file(pn, v, file_name, file_bytes)
              if file_bytes is not None else None)

    item = {
        "pn": pn, "v": v, "label": label, "date": date,
        "file_name": file_name, "part_col": part_col, "row_count": len(rows),
        "data_s3_key": data_s3_key, "content_hash": new_hash,
    }
    if s3_key:
        item["s3_key"] = s3_key

    try:
        _versions().put_item(Item=item, ConditionExpression="attribute_not_exists(v)")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ValueError("Concurrent upload detected — please retry")
        raise

    # Denormalize latest_version/latest_date onto the assembly item so
    # list_assemblies() can Scan once instead of querying Versions per pn.
    assembly = _assemblies().get_item(Key={"pn": pn}).get("Item")
    update_expr = "SET latest_version = :v, latest_date = :d"
    values = {":v": v, ":d": date}
    if assembly and not assembly.get("part_col"):
        update_expr += ", part_col = :p"
        values[":p"] = part_col
    _assemblies().update_item(
        Key={"pn": pn},
        UpdateExpression=update_expr,
        ExpressionAttributeValues=values,
    )
    return v


def delete_version(pn: str, v: int) -> None:
    resp = _versions().query(
        KeyConditionExpression=Key("pn").eq(pn),
        ScanIndexForward=False,
        Limit=1,
    )
    if not resp["Items"]:
        raise ValueError("No versions exist")
    top = resp["Items"][0]
    max_v = int(top["v"])
    if v != max_v:
        raise ValueError(
            f"Only the latest version (V{max_v}) can be deleted to preserve history"
        )
    _versions().delete_item(Key={"pn": pn, "v": v})
    # Delete DynamoDB metadata first, then the S3 objects it pointed to —
    # never leave a pointer referencing already-deleted S3 data.
    s3_store.delete_version_files(top.get("s3_key"), top.get("data_s3_key"))

    # Re-point the assembly's denormalized latest_version/latest_date at the
    # new top version (or clear them if none remain).
    new_top = _versions().query(
        KeyConditionExpression=Key("pn").eq(pn),
        ScanIndexForward=False,
        Limit=1,
    )["Items"]
    if new_top:
        _assemblies().update_item(
            Key={"pn": pn},
            UpdateExpression="SET latest_version = :v, latest_date = :d",
            ExpressionAttributeValues={":v": int(new_top[0]["v"]), ":d": new_top[0]["date"]},
        )
    else:
        _assemblies().update_item(
            Key={"pn": pn},
            UpdateExpression="REMOVE latest_version, latest_date",
        )


def get_version(pn, v) -> Optional[dict]:
    resp = _versions().get_item(Key={"pn": pn, "v": v})
    row = resp.get("Item")
    if not row:
        return None
    row = dict(row)
    row["v"] = int(row["v"])
    row["row_count"] = int(row.get("row_count", 0))
    payload = s3_store.get_version_data(row.get("data_s3_key"))
    row["headers"] = payload["headers"] if payload else []
    row["rows"] = payload["rows"] if payload else []
    return row


def set_bom(pn, headers, part_col, rows, file_name):
    _boms().put_item(Item={
        "pn": pn, "headers": _dump(headers), "part_col": part_col,
        "rows": _dump(rows), "file_name": file_name, "uploaded_at": now_iso(),
    })


def get_bom(pn) -> Optional[dict]:
    resp = _boms().get_item(Key={"pn": pn})
    row = resp.get("Item")
    if not row:
        return None
    row = dict(row)
    row["headers"] = _load(row.get("headers"), [])
    row["rows"] = _load(row.get("rows"), [])
    return row


def set_all_bom(headers, rows, file_name):
    _all_bom().put_item(Item={
        "id": "1", "headers": _dump(headers), "rows": _dump(rows),
        "file_name": file_name, "row_count": len(rows), "uploaded_at": now_iso(),
    })


def get_all_bom() -> Optional[dict]:
    resp = _all_bom().get_item(Key={"id": "1"})
    row = resp.get("Item")
    if not row:
        return None
    row = dict(row)
    row["headers"] = _load(row.get("headers"), [])
    row["rows"] = _load(row.get("rows"), [])
    return row


def get_all_bom_status() -> Optional[dict]:
    resp = _all_bom().get_item(
        Key={"id": "1"}, ProjectionExpression="file_name, row_count, uploaded_at",
    )
    row = resp.get("Item")
    return dict(row) if row else None


def search_parts(q: str) -> list:
    """Search only in the latest version of each assembly (current state)."""
    q_lower = q.strip().lower()
    if not q_lower:
        return []
    hits = []
    resp = _assemblies().scan(ProjectionExpression="pn, latest_version")
    for a in resp["Items"]:
        if not a.get("latest_version"):
            continue
        pn = a["pn"]
        v = int(a["latest_version"])
        ver = _versions().get_item(Key={"pn": pn, "v": v}).get("Item")
        if not ver:
            continue
        payload = s3_store.get_version_data(ver.get("data_s3_key"))
        headers = payload["headers"] if payload else []
        rows = payload["rows"] if payload else []
        for r in rows:
            blob = " ".join(str(x).lower() for x in r["cells"].values())
            if q_lower in (r["_key"] or "").lower() or q_lower in blob:
                hits.append({
                    "assembly": pn, "version": v, "part": r["_key"],
                    "cells": r["cells"], "headers": headers,
                })
                if len(hits) >= 200:
                    return hits
    return hits


# ── Audit trail (used by audit.py) ───────────────────────────────────────────

def add_audit_entry(ts, action, pn, detail):
    _audit().put_item(Item={
        "pk": "AUDIT",
        "sk": f"{ts}#{uuid.uuid4().hex[:8]}",
        "ts": ts, "action": action, "pn": pn or "", "detail": detail or "",
    })


def get_audit_entries(pn=None, limit=200):
    if pn:
        resp = _audit().query(
            IndexName="pn-index",
            KeyConditionExpression=Key("pn").eq(pn),
            ScanIndexForward=False,
            Limit=limit,
        )
    else:
        resp = _audit().query(
            KeyConditionExpression=Key("pk").eq("AUDIT"),
            ScanIndexForward=False,
            Limit=limit,
        )
    return [
        {"ts": i["ts"], "action": i["action"], "pn": i.get("pn", ""), "detail": i.get("detail", "")}
        for i in resp["Items"]
    ]
