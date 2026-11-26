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
PART_INDEX_TABLE = TABLE_PREFIX + "PartIndex"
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


def _part_index():
    return _dynamo().Table(PART_INDEX_TABLE)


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
    ensure(
        PART_INDEX_TABLE,
        [{"AttributeName": "part_no", "KeyType": "HASH"},
         {"AttributeName": "assembly_version", "KeyType": "RANGE"}],
        [{"AttributeName": "part_no", "AttributeType": "S"},
         {"AttributeName": "assembly_version", "AttributeType": "S"}],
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
    delete_parts_from_index(pn, v)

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


# ── Part Index ───────────────────────────────────────────────────────────────

def index_parts_for_version(pn: str, v: int, rows: list, part_col: str, assembly_name: str, headers: list = None):
    print(f"DEBUG: index_parts_for_version called for pn={pn}, v={v}")
    if not rows:
        print(f"DEBUG: rows is empty for pn={pn}, v={v}. Skipping indexing.")
        return
    
    # Determine the column header for description: prefer the column immediately after part_col
    desc_col = None
    if headers and part_col in headers:
        part_idx = headers.index(part_col)
        if part_idx + 1 < len(headers):
            desc_col = headers[part_idx + 1]
            
    print(f"DEBUG: part_col for pn={pn}, v={v}: {part_col}")
    items = []
    for i, row in enumerate(rows):
        cells = row.get("cells", {})
        part_no = str(cells.get(part_col) or cells.get("Part No") or cells.get("part_no") or "").strip()
        print(f"DEBUG: Row {i}, Extracted part_no: '{part_no}'")
        if not part_no or part_no.lower() in ("nan", "none", ""):
            print(f"DEBUG: Skipping row {i} due to empty/invalid part_no: '{part_no}'")
            continue
        items.append({
            "part_no": part_no,
            "assembly_version": f"{pn}#v{v}",
            "pn": pn,
            "v": v,
            "assembly_name": assembly_name or "",
            "description": str(cells.get("Description") or cells.get("Part Description") or "").strip(),
            "tooling": str(cells.get("Tooling") or "").strip(),
            "net_rmc": str(cells.get("Net RMC") or "0"),
            "bought_out_rate": str(cells.get("Bought Out") or "0"),
            "total_cost": str(cells.get("Total Cost FOR TML") or cells.get("Total Cost") or "0"),
            "created_at": now_iso(),
        })

    print(f"DEBUG: Final items list for pn={pn}, v={v} (count: {len(items)}): {items}")
    if not items:
        print(f"DEBUG: No valid items to index for pn={pn}, v={v}.")
        return

    try:
        with _part_index().batch_writer() as batch:
            for item in items:
                batch.put_item(Item=item)
        print(f"DEBUG: Successfully indexed {len(items)} items for pn={pn}, v={v}.")
    except Exception as e:
        print(f"Indexing error: {e}")


def search_parts(q: str) -> list:
    try:
        res = _part_index().query(KeyConditionExpression=Key('part_no').eq(q.strip()))
        items = res.get('Items', [])

        # Filter out stale entries where the assembly or version no longer exists
        valid = []
        for item in items:
            pn = item.get("pn")
            v = item.get("v")
            if pn is None or v is None:
                continue
            ver_resp = _versions().get_item(Key={"pn": pn, "v": v})
            if ver_resp.get("Item"):
                valid.append(item)

        return valid
    except Exception as e:
        print(f"Search error: {e}")
        return []


def delete_parts_from_index(pn: str, v: int):
    assembly_version_to_delete = f"{pn}#v{v}"
    try:
        items_to_delete = []
        # Scan to find all items for the given assembly_version
        response = _part_index().scan(
            FilterExpression="assembly_version = :val",
            ExpressionAttributeValues={":val": assembly_version_to_delete}
        )
        items_to_delete.extend(response.get('Items', []))

        # Handle pagination
        while 'LastEvaluatedKey' in response:
            response = _part_index().scan(
                FilterExpression="assembly_version = :val",
                ExpressionAttributeValues={":val": assembly_version_to_delete},
                ExclusiveStartKey=response['LastEvaluatedKey']
            )
            items_to_delete.extend(response.get('Items', []))

        if items_to_delete:
            with _part_index().batch_writer() as batch:
                for item in items_to_delete:
                    batch.delete_item(
                        Key={
                            'part_no': item['part_no'],
                            'assembly_version': item['assembly_version']
                        }
                    )
    except Exception as e:
        print(f"Error deleting items from PartIndex: {e}")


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
