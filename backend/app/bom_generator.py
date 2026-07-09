"""Generate a single assembly's BOM from the master all_bom dataset.

Ported from individual_bom(1).py's explosion logic (parse_rm_desc,
build_index, get_bom_rows) — the Excel-writing pieces of that script are not
needed here since we only need flat {headers, rows, part_col} data for
bommod.validate().
"""
import re
import pandas as pd

LEVEL_TYPE_MAP = {
    0: 'SA', 1: 'Module', 2: 'Assembly', 3: 'Component',
    4: 'Sub-Component', 5: 'Detail Part',
}

BOM_COLS = [
    'LEVEL', 'PART NO', 'PART NAME', 'TYPE', 'COMP TYPE', 'VALIDITY',
    'SEQ NO', 'BOM TYPE', 'OPERATION CODE', 'OPERATION NAME',
    'RM CODE', 'RM TYPE', 'MATERIAL GRADE', 'THK (MM)', 'BLANK WIDTH',
    'BLANK LENGTH', 'NO. COMP/ BLANK', 'I/P WT. (KG)', 'FINISH WEIGHT (KG)',
    'SCRAP WT. (KG)',
]


class BomGenerationError(Exception):
    pass


# ══════════════════════════════════════════════════════════════════════════
#  MATERIAL DESCRIPTION PARSER (unchanged from individual_bom(1).py)
# ══════════════════════════════════════════════════════════════════════════

def parse_rm_desc(raw):
    """Parse (rm_type, thk, blank_width, blank_length, material_grade) from a
    BomPartDesc string. Returns None for any field it cannot determine."""
    if not raw or (not isinstance(raw, str) and pd.isna(raw)):
        return None, None, None, None, None

    desc = str(raw).split('|')[0].strip()

    RM_TYPES = {'HR', 'CR', 'GI', 'GP', 'MS', 'SS'}
    rm_type = None
    for tok in re.findall(r'[A-Za-z]+', desc):
        if tok.upper() in RM_TYPES:
            rm_type = tok.upper()
            break

    clean = re.sub(r'[\[\]_()\{\}]', ' ', desc)
    clean = re.sub(r'(\d)([A-Za-z])(?![Mm])', r'\1 \2', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()

    NON_GRADE = {
        'HR', 'CR', 'GI', 'GP', 'MS', 'SS', 'STRIP', 'STRIPS', 'SHEET', 'SHEETS', 'PIPE',
        'OFFCUT', 'CHANNEL', 'PLATE', 'SUPPORT', 'RUPD', 'OD', 'ID', 'MM', 'RM', 'FG', 'SFG',
        'NA', 'NO', 'NOS', 'PCS', 'KG', 'MTR', 'MT', 'PICKLING', 'ROUND', 'FLAT', 'CUT',
        'ANGLE', 'BAR', 'ROD', 'WIRE', 'COIL', 'ROLL', 'TUBE', 'SQUARE', 'HEX', 'OFF', 'PICKLE',
    }

    thk = bw = bl = None
    dim_end = None

    for pat, kind in [
        (r'(\d+\.?\d*)\s+OD\s*\*?\s*(\d+\.?\d*)\s*[Mm][Mm]\s*\*?\s*(\d+\.?\d*)', 'tube_od'),
        (r'(\d+\.?\d*)\*(\d+\.?\d*)[Mm][Mm]\*(\d+\.?\d*)', 'pipe'),
        (r'(\d+\.?\d*)[Mm][Mm]\*(\d+\.?\d*)\*(\d+\.?\d*)', 'sheet'),
        (r'(\d+\.?\d*)[Mm][Mm]\s+(\d+\.?\d*)\*(\d+\.?\d*)', 'sheet'),
        (r'(\d+\.?\d*)\s*[Xx]\s*(\d+\.?\d*)\s*[Xx]\s*(\d+\.?\d*)\s*[Xx]\s*(\d+\.?\d*)', 'angle4'),
        (r'(\d+\.?\d*)\s*[Xx]\s*(\d+\.?\d*)\s*[Xx]\s*(\d+\.?\d*)', 'angle3'),
        (r'(\d+\.?\d*)\*(\d+\.?\d*)\*(\d+\.?\d*)', 'plain'),
    ]:
        m = re.search(pat, clean)
        if m:
            if kind == 'tube_od':
                bw, thk, bl = float(m.group(1)), float(m.group(2)), float(m.group(3))
            elif kind == 'pipe':
                bw, thk, bl = float(m.group(1)), float(m.group(2)), float(m.group(3))
            elif kind == 'angle4':
                bw, thk, bl = float(m.group(1)), float(m.group(3)), float(m.group(4))
            elif kind == 'angle3':
                bw, thk, bl = float(m.group(1)), float(m.group(3)), None
            else:
                thk, bw, bl = float(m.group(1)), float(m.group(2)), float(m.group(3))
            dim_end = m.end()
            break

    def is_grade(tok):
        if re.fullmatch(r'[\d\.]+', tok):
            return False
        if re.fullmatch(r'\d+[Mm][Mm]', tok):
            return False
        if re.fullmatch(r'[Xx]\d+(?:\.\d+)?', tok):
            return False
        if tok.upper() in NON_GRADE:
            return False
        for kw in NON_GRADE:
            if tok.upper().startswith(kw) and len(tok) > len(kw):
                return False
        return True

    def first_grade(text):
        for tok in re.findall(r'[A-Za-z0-9][A-Za-z0-9\-]*', text):
            if is_grade(tok):
                normalized = re.sub(r'[^A-Za-z0-9]', '', tok).upper()
                return normalized if normalized else None
        return None

    if dim_end is not None:
        grade = first_grade(clean[dim_end:])
    else:
        grade = first_grade(clean)

    if grade in {'OFF', 'CUT', 'OFFCUT'}:
        grade = None

    return rm_type, thk, bw, bl, grade


# ══════════════════════════════════════════════════════════════════════════
#  DATA LOADING / INDEXING
# ══════════════════════════════════════════════════════════════════════════

def build_index(df: pd.DataFrame) -> dict:
    """Return {item_no: DataFrame-of-rows} for fast lookup."""
    return {k: v for k, v in df.groupby('ItemNo')}


def _empty() -> dict:
    return {c: None for c in BOM_COLS}


# ══════════════════════════════════════════════════════════════════════════
#  BOM ROW BUILDER (unchanged recursive explosion from individual_bom(1).py)
# ══════════════════════════════════════════════════════════════════════════

def get_bom_rows(item_no: str, item_index: dict, level: int = 0,
                  validity=None, visited: frozenset = frozenset()) -> list:
    """Recursively build BOM output rows for item_no.

    - Primary BOM  = rows where ItemAlt == 0 (or NaN treated as 0)
    - Operations    = unique OPNo sorted ascending -> SEQ NO
    - RM rows       = PartType == 'RM' -> parse dimensions from BomPartDesc
    - COM/BOM rows  = PartType in ('COM','BOM')
    - Children       = unique BOM_ItemNo from primary rows, in first-seen order
    - For SFG children that exist in item_index -> recurse at level+1
    - For unknown children -> emit a single summary row
    """
    item_no = str(item_no).strip()
    if item_no not in item_index or item_no in visited:
        return []

    visited = visited | {item_no}
    grp = item_index[item_no]

    primary = grp[grp['ItemAlt'].fillna(0) == 0].copy()
    if primary.empty:
        primary = grp.copy()

    first = primary.iloc[0]
    item_desc = first['ItemDesc']
    group_name = str(first['GroupName']).strip() if pd.notna(first['GroupName']) else None

    rm_rows = primary[primary['PartType'].fillna('') == 'RM']
    non_rm_rows = primary[primary['PartType'].fillna('') != 'RM'].drop_duplicates('OPNo')
    ops = (pd.concat([rm_rows, non_rm_rows])
           .sort_values('OPNo', kind='mergesort')
           .reset_index(drop=True))

    finish_weight = None
    for _, op in ops[::-1].iterrows():
        w = op.get('WIPwt')
        if pd.notna(w) and w != 0:
            finish_weight = float(w)
            break

    level_label = float(level)
    part_type_label = LEVEL_TYPE_MAP.get(level, 'Detail Part')

    rows = []
    header_written = False

    for _, op in ops.iterrows():
        part_code = str(op.get('PartCode', '') or '').strip()
        op_code = part_code.split('_')[0] if part_code else None
        op_name = op['OPName'] if pd.notna(op.get('OPName')) else None
        seq_no = float(op['OPNo']) if pd.notna(op.get('OPNo')) else None
        bom_type = str(op['PartType']).strip() if pd.notna(op.get('PartType')) else None

        rm_code = rm_type = mat_grade = thk = bw = bl = ip_wt = scrap_wt = no_comp = None
        op_fw = None

        if bom_type == 'RM':
            bom_part = op.get('BomPartCode')
            bom_desc = op.get('BomPartDesc')
            if pd.notna(bom_part) and str(bom_part).strip():
                rm_code = str(bom_part).split('|')[0].strip()
            if pd.notna(bom_desc):
                rm_type, thk, bw, bl, mat_grade = parse_rm_desc(str(bom_desc))
            scrap = op.get('ScrapQty')
            scrap_wt = float(scrap) if pd.notna(scrap) and scrap != 0 else None
            w = op.get('WIPwt')
            op_fw = float(w) if pd.notna(w) and w != 0 else None
            ip_wt = round((op_fw or 0) + (scrap_wt or 0), 6) or None
            no_comp = None
            if thk and bw and bl and ip_wt:
                try:
                    no_comp = round((thk * bw * bl * 7.85e-6) / ip_wt)
                except ZeroDivisionError:
                    no_comp = None
        elif bom_type in ('COM', 'BOM'):
            w = op.get('WIPwt')
            op_fw = float(w) if pd.notna(w) and w != 0 else None

        r = _empty()

        if not header_written:
            r['LEVEL'] = level_label
            r['PART NO'] = item_no
            r['PART NAME'] = item_desc
            r['TYPE'] = part_type_label
            r['COMP TYPE'] = group_name
            r['VALIDITY'] = validity
            header_written = True

        r['SEQ NO'] = seq_no
        r['BOM TYPE'] = bom_type
        r['OPERATION CODE'] = op_code
        r['OPERATION NAME'] = op_name
        r['RM CODE'] = rm_code
        r['RM TYPE'] = rm_type
        r['MATERIAL GRADE'] = mat_grade
        r['THK (MM)'] = thk
        r['BLANK WIDTH'] = bw
        r['BLANK LENGTH'] = bl
        r['I/P WT. (KG)'] = ip_wt
        r['SCRAP WT. (KG)'] = scrap_wt
        r['NO. COMP/ BLANK'] = no_comp

        last_seq = ops.iloc[-1]['OPNo']
        if bom_type == 'RM':
            r['FINISH WEIGHT (KG)'] = op_fw
        elif seq_no == last_seq:
            r['FINISH WEIGHT (KG)'] = finish_weight
        else:
            r['FINISH WEIGHT (KG)'] = op_fw if op_fw else None

        rows.append(r)

    child_rows_df = primary[
        primary['BOM_ItemNo'].notna() &
        (primary['BOM_ItemNo'] != 'nan') &
        (primary['BOM_ItemNo'] != '')
    ]

    seen_children = {}
    for _, cr in child_rows_df.iterrows():
        cid = str(cr['BOM_ItemNo']).strip()
        if cid not in seen_children:
            seen_children[cid] = cr

    for cid, cr in seen_children.items():
        child_validity = cr['BOMItem_BOMQty'] if pd.notna(cr.get('BOMItem_BOMQty')) else None
        child_desc = cr['BOM_ItemDesc'] if pd.notna(cr.get('BOM_ItemDesc')) else None
        if pd.notna(child_validity):
            child_validity = float(child_validity)

        if cid in item_index:
            child_data = get_bom_rows(cid, item_index,
                                       level=level + 1,
                                       validity=child_validity,
                                       visited=visited)
            rows.extend(child_data)
        else:
            r = _empty()
            r['LEVEL'] = float(level + 1)
            r['PART NO'] = cid
            r['PART NAME'] = child_desc
            r['TYPE'] = LEVEL_TYPE_MAP.get(level + 1, 'Detail Part')
            r['VALIDITY'] = child_validity
            rows.append(r)

    return rows


# ══════════════════════════════════════════════════════════════════════════
#  ENTRY POINT — flatten the exploded tree into {headers, rows, part_col}
# ══════════════════════════════════════════════════════════════════════════

def generate_bom_for_pn(pn: str, headers: list, rows: list) -> dict:
    """rows/headers = the stored all_bom dataset (list of dicts, list of str).

    Returns {headers, rows, part_col} in the same shape store.get_bom() /
    bommod.validate() already expect: one row per part number appearing
    anywhere in the exploded tree, with a 'Validity' column carrying
    BOMItem_BOMQty (the part's quantity per its immediate parent).
    """
    pn = str(pn).strip()
    df = pd.DataFrame(rows, columns=headers)
    if 'ItemNo' not in df.columns or 'BOM_ItemNo' not in df.columns:
        raise BomGenerationError("all_bom dataset is missing required columns 'ItemNo'/'BOM_ItemNo'")
    df['ItemNo'] = df['ItemNo'].astype(str).str.strip()
    df['BOM_ItemNo'] = df['BOM_ItemNo'].astype(str).str.strip()

    item_index = build_index(df)
    if pn not in item_index:
        raise BomGenerationError(f"Part number '{pn}' was not found in the master all_bom dataset")

    exploded = get_bom_rows(pn, item_index)

    part_rows = []
    seen = set()
    for r in exploded:
        if not r['PART NO'] or r['PART NO'] in seen:
            continue
        seen.add(r['PART NO'])
        part_rows.append(r)

    out_headers = ['Part No', 'Part Name', 'Level', 'Type', 'Validity']
    out_rows = [
        {
            "cells": {
                "Part No": r['PART NO'],
                "Part Name": r['PART NAME'],
                "Level": r['LEVEL'],
                "Type": r['TYPE'],
                "Validity": r['VALIDITY'],
            },
            "_key": r['PART NO'],
        }
        for r in part_rows
    ]

    return {"headers": out_headers, "rows": out_rows, "part_col": "Part No"}
