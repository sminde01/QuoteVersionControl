"""S3-backed storage for raw uploaded assembly files and parsed version data.

Each assembly gets a folder (prefix); every version's original upload
(.xlsx or .json) lives as one object inside it, alongside its parsed
headers/rows (or delta) JSON blob:

    s3://<S3_BUCKET>/assemblies/<pn>/v<v><ext>
    s3://<S3_BUCKET>/assemblies/<pn>/v<v>_data.json
"""
import json
import os
from typing import Optional

import boto3
from botocore.exceptions import ClientError

_client = None
BUCKET = os.environ.get("S3_BUCKET", "quote-version-data")


def _get_client():
    global _client
    if _client is None:
        _client = boto3.client(
            "s3",
            endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None,
            region_name=os.environ.get("AWS_REGION", "ap-south-1"),
        )
    return _client


def version_key(pn: str, v: int, file_name: str) -> str:
    ext = os.path.splitext(file_name or "")[1] or ".bin"
    return f"assemblies/{pn}/v{v}{ext}"


def put_version_file(pn: str, v: int, file_name: str, data: bytes) -> str:
    """Upload a version's raw file to S3 and return its key."""
    key = version_key(pn, v, file_name)
    _get_client().put_object(Bucket=BUCKET, Key=key, Body=data)
    return key


def get_version_file(key: str) -> Optional[bytes]:
    """Fetch a version's raw file from S3, or None if it doesn't exist."""
    try:
        obj = _get_client().get_object(Bucket=BUCKET, Key=key)
        return obj["Body"].read()
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise


def data_key(pn: str, v: int) -> str:
    return f"assemblies/{pn}/v{v}_data.json"


def put_version_data(pn: str, v: int, payload: dict) -> str:
    """Upload a version's parsed {headers, data} JSON to S3 and return its key."""
    key = data_key(pn, v)
    body = json.dumps(payload, default=str).encode("utf-8")
    _get_client().put_object(Bucket=BUCKET, Key=key, Body=body, ContentType="application/json")
    return key


def get_version_data(key: Optional[str]) -> Optional[dict]:
    """Fetch a version's parsed {headers, data} JSON from S3, or None if missing."""
    if not key:
        return None
    try:
        obj = _get_client().get_object(Bucket=BUCKET, Key=key)
        return json.loads(obj["Body"].read())
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise


def delete_version_files(*keys: Optional[str]) -> None:
    """Delete a version's S3 objects (raw file + parsed data). Missing keys
    are skipped; DeleteObject is idempotent, so a key that's already gone
    doesn't raise."""
    client = _get_client()
    for key in keys:
        if key:
            client.delete_object(Bucket=BUCKET, Key=key)


def assembly_prefix(pn: str) -> str:
    return f"assemblies/{pn}/"


def copy_prefix(old_prefix: str, new_prefix: str) -> None:
    """Copy every object under old_prefix to the same relative path under
    new_prefix (used to move an assembly's files when it's renamed)."""
    client = _get_client()
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix=old_prefix):
        for obj in page.get("Contents", []):
            new_key = new_prefix + obj["Key"][len(old_prefix):]
            client.copy_object(Bucket=BUCKET, CopySource={"Bucket": BUCKET, "Key": obj["Key"]}, Key=new_key)


def delete_prefix(prefix: str) -> None:
    """Delete every object under a prefix (whole-assembly delete, or cleanup
    of the old prefix after a rename)."""
    client = _get_client()
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix=prefix):
        keys = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
        if keys:
            client.delete_objects(Bucket=BUCKET, Delete={"Objects": keys})


def get_presigned_url(key: str, file_name: str, expires_in: int = 300) -> str:
    """Return a short-lived URL the client can download the object from directly."""
    return _get_client().generate_presigned_url(
        "get_object",
        Params={
            "Bucket": BUCKET,
            "Key": key,
            "ResponseContentDisposition": f'attachment; filename="{file_name}"',
        },
        ExpiresIn=expires_in,
    )
