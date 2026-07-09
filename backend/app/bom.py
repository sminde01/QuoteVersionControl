"""Validate a quote version against a BOM."""
import re

QTY_RE = re.compile(r"qty|quantity|validity", re.I)


def _find_qty_col(headers):
    for h in headers:
        if QTY_RE.search(h):
            return h
    return None


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def validate(version, bom):
    q_part = version["part_col"]
    b_part = bom["part_col"]
    q_qty = _find_qty_col(version["headers"])
    b_qty = _find_qty_col(bom["headers"])

    q_map = {r["_key"]: r["cells"] for r in version["rows"] if r["_key"]}
    b_map = {r["_key"]: r["cells"] for r in bom["rows"] if r["_key"]}

    missing, extra, qty_mismatch, ok = [], [], [], []

    for key, bcells in b_map.items():
        if key not in q_map:
            missing.append({"part": key, "bom_qty": bcells.get(b_qty, "") if b_qty else ""})
        else:
            qcells = q_map[key]
            bq = _num(bcells.get(b_qty)) if b_qty else None
            qq = _num(qcells.get(q_qty)) if q_qty else None
            if bq is not None and qq is not None and bq != qq:
                qty_mismatch.append({"part": key, "bom_qty": bq, "quote_qty": qq})
            else:
                ok.append({"part": key})

    for key in q_map:
        if key not in b_map:
            extra.append({"part": key})

    total = len(b_map)
    passed = total > 0 and not missing and not qty_mismatch and not extra
    return {
        "passed": passed, "bom_parts": total, "quote_parts": len(q_map),
        "missing": missing, "extra": extra, "qty_mismatch": qty_mismatch,
        "ok_count": len(ok), "qty_col_quote": q_qty, "qty_col_bom": b_qty,
    }
