"""Storage backend for QuoteVault.

DynamoDB + S3 backend: metadata (assemblies / versions / boms /
all_bom_dataset / audit_log) lives in DynamoDB; raw uploaded files live in
S3 via s3_store. Every version stores its full headers/rows JSON in S3 (no
snapshot/delta compression).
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


def update_assembly(pn: str, new_pn: Optional[str], new_name: Optional[str]) -> dict:
    """Rename an assembly's number and/or update its name. pn is the
    partition key for both tables and the S3 prefix, so renaming means
    copying every version row and S3 object to the new pn, then removing
    the old ones — there's no in-place key update in DynamoDB or S3."""
    a = _assemblies().get_item(Key={"pn": pn}).get("Item")
    if not a:
        raise ValueError("Assembly not found")

    target_pn = (new_pn or pn).strip()
    if not target_pn:
        raise ValueError("Assembly number cannot be empty")
    name = (new_name if new_name is not None else a["name"]).strip() or "(unnamed)"

    if target_pn == pn:
        _assemblies().update_item(
            Key={"pn": pn},
            UpdateExpression="SET #n = :n",
            ExpressionAttributeNames={"#n": "name"},
            ExpressionAttributeValues={":n": name},
        )
        return {"pn": pn, "name": name}

    try:
        _assemblies().put_item(
            Item={**a, "pn": target_pn, "name": name},
            ConditionExpression="attribute_not_exists(pn)",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ValueError(f"Assembly '{target_pn}' already exists")
        raise

    # Each version's s3_key/data_s3_key embed the old pn in their path
    # (see s3_store.version_key/data_key) — copy_prefix() moves the actual
    # objects to the same relative path under the new prefix, so the stored
    # keys must be recomputed to match or they'd keep pointing at the
    # now-deleted old location.
    versions = _versions().query(KeyConditionExpression=Key("pn").eq(pn))["Items"]
    for v in versions:
        new_item = dict(v)
        new_item["pn"] = target_pn
        if v.get("data_s3_key"):
            new_item["data_s3_key"] = s3_store.data_key(target_pn, int(v["v"]))
        if v.get("s3_key"):
            new_item["s3_key"] = s3_store.version_key(target_pn, int(v["v"]), v.get("file_name") or "")
        _versions().put_item(Item=new_item)

    s3_store.copy_prefix(s3_store.assembly_prefix(pn), s3_store.assembly_prefix(target_pn))

    with _versions().batch_writer() as batch:
        for v in versions:
            batch.delete_item(Key={"pn": pn, "v": v["v"]})
    s3_store.delete_prefix(s3_store.assembly_prefix(pn))
    _assemblies().delete_item(Key={"pn": pn})

    return {"pn": target_pn, "name": name}


def delete_assembly(pn: str) -> bool:
    """Delete an assembly: every version row, every S3 object under its
    prefix (raw files + parsed data), then the assembly row itself."""
    if not _assemblies().get_item(Key={"pn": pn}).get("Item"):
        return False

    versions = _versions().query(KeyConditionExpression=Key("pn").eq(pn))["Items"]
    with _versions().batch_writer() as batch:
        for v in versions:
            batch.delete_item(Key={"pn": pn, "v": v["v"]})

    s3_store.delete_prefix(s3_store.assembly_prefix(pn))
    _assemblies().delete_item(Key={"pn": pn})
    return True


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
