"""Parse uploaded Excel/CSV into headers + rows, detecting the header row
and Part No column dynamically."""
import io
import re
import pandas as pd

PART_RE = re.compile(r"part\s*no|part\s*number|part\s*#", re.I)


def _norm(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _read_matrix(file_bytes, filename):
    name = filename.lower()
    bio = io.BytesIO(file_bytes)
    if name.endswith(".csv"):
        df = pd.read_csv(bio, header=None, dtype=str, keep_default_na=False)
    elif name.endswith(".xls"):
        df = pd.read_excel(bio, header=None, dtype=str, engine="xlrd")
    else:
        df = pd.read_excel(bio, header=None, dtype=str, engine="openpyxl")
    matrix = df.fillna("").values.tolist()
    return [row for row in matrix if any(_norm(c) != "" for c in row)]


def _find_header(matrix):
    for i, row in enumerate(matrix[:30]):
        low = [_norm(c).lower() for c in row]
        if any(PART_RE.search(c) for c in low) and sum(1 for c in low if c) >= 2:
            return i
    return 0


def _guess_part_col(headers):
    low = [h.lower() for h in headers]
    for i, h in enumerate(low):
        if PART_RE.search(h):
            return i
    for i, h in enumerate(low):
        if "part" in h or "sku" in h:
            return i
    return 0


def _colname(i):
    s = ""
    i += 1
    while i > 0:
        m = (i - 1) % 26
        s = chr(65 + m) + s
        i = (i - 1) // 26
    return s


def parse_file(file_bytes, filename):
    matrix = _read_matrix(file_bytes, filename)
    if not matrix:
        raise ValueError("Sheet is empty")
    hr = _find_header(matrix)
    raw_headers = [_norm(c) for c in matrix[hr]]

    seen, headers = {}, []
    for i, h in enumerate(raw_headers):
        label = h or f"Col {_colname(i)}"
        if label in seen:
            seen[label] += 1
            label = f"{label} ({seen[label]})"
        else:
            seen[label] = 1
        headers.append(label)

    part_idx = _guess_part_col(headers)
    part_col = headers[part_idx]

    rows = []
    for raw in matrix[hr + 1:]:
        cells = {h: (_norm(raw[i]) if i < len(raw) else "") for i, h in enumerate(headers)}
        key = _norm(raw[part_idx]) if part_idx < len(raw) else ""
        rows.append({"cells": cells, "_key": key})

    return headers, rows, part_col
