"""Parse an uploaded all_bom Excel/CSV file into headers + rows.

Adapted from individual_bom(1).py's load_data(): the header row is
auto-detected by scanning for a column literally named 'ItemNo'. Unlike
app/parser.py (which forces every cell to a string), numeric columns here
must stay numeric — bom_generator.get_bom_rows() relies on real number
comparisons (ItemAlt == 0, OPNo sorting, WIPwt != 0, etc.), matching how the
original standalone script reads the file.
"""
import io
import pandas as pd


def _engine(filename: str):
    name = filename.lower()
    if name.endswith(".xls"):
        return "xlrd"
    return "openpyxl"


def parse_all_bom(file_bytes: bytes, filename: str):
    """Returns (headers, rows) where rows is a list of {header: value} dicts,
    JSON-safe (NaN -> None), ready to be stored and rebuilt into a DataFrame
    later by bom_generator.generate_bom_for_pn."""
    name = filename.lower()
    is_csv = name.endswith(".csv")

    if is_csv:
        raw = pd.read_csv(io.BytesIO(file_bytes), header=None)
    else:
        raw = pd.read_excel(io.BytesIO(file_bytes), header=None, engine=_engine(filename))

    header_row = None
    for i, row in raw.iterrows():
        if 'ItemNo' in row.values:
            header_row = i
            break
    if header_row is None:
        raise ValueError("Could not find header row with 'ItemNo' in the file.")

    if is_csv:
        df = pd.read_csv(io.BytesIO(file_bytes), header=header_row)
    else:
        df = pd.read_excel(io.BytesIO(file_bytes), header=header_row, engine=_engine(filename))

    if df.empty:
        raise ValueError("all_bom file has no data rows")
    if 'ItemNo' not in df.columns or 'BOM_ItemNo' not in df.columns:
        raise ValueError("all_bom file is missing required columns 'ItemNo'/'BOM_ItemNo'")

    df['ItemNo'] = df['ItemNo'].astype(str).str.strip()
    df['BOM_ItemNo'] = df['BOM_ItemNo'].astype(str).str.strip()

    headers = [str(h).strip() for h in df.columns]
    df.columns = headers
    rows = df.where(pd.notnull(df), None).to_dict(orient="records")
    return headers, rows
