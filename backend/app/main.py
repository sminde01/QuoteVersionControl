from dotenv import load_dotenv
load_dotenv()

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, APIRouter, UploadFile, File, Form, HTTPException, Depends
from fastapi.responses import Response, RedirectResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import copy

from . import store, parser, diff as diffmod, bom as bommod, audit
from . import all_bom_parser, bom_generator
from . import auth
from .models import AssemblyCreate, AssemblyUpdate, RollbackRequest


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init_db()
    yield


app = FastAPI(title="QuoteVault API", version="1.0", lifespan=lifespan)

_allowed_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_allowed_origins,
                   allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

# All application endpoints live under /api so they never collide with the
# React SPA that this same container serves (see the static mount + catch-all
# at the bottom of this file). nginx strips the external /quote_vault prefix,
# so in production the browser hits /quote_vault/api/... and the container
# sees /api/...
api = APIRouter(prefix="/api")


@app.get("/health")
def health():
    """Unauthenticated liveness probe (nginx hits this without the auth gate)."""
    return {"status": "ok"}


@api.get("/health")
def api_health():
    return {"status": "ok"}


@api.get("/")
def root():
    return {"service": "QuoteVault", "status": "ok"}


@api.get("/me")
def me(user: dict = Depends(auth.current_user)):
    return user


@api.get("/assemblies")
def list_assemblies(user: dict = Depends(auth.current_user)):
    return store.list_assemblies()


@api.post("/assemblies")
def create_assembly(body: AssemblyCreate, user: dict = Depends(auth.require_editor)):
    if not store.create_assembly(body.pn, body.name):
        raise HTTPException(400, f"Assembly '{body.pn}' already exists or is invalid")
    audit.record("create_assembly", body.pn, body.name)
    return {"pn": body.pn.strip(), "name": body.name}


@api.get("/assemblies/{pn}")
def get_assembly(pn: str, user: dict = Depends(auth.current_user)):
    a = store.get_assembly(pn)
    if not a:
        raise HTTPException(404, "Assembly not found")
    versions = [{"v": v["v"], "label": v["label"], "date": v["date"],
                 "file_name": v["file_name"], "row_count": v["row_count"]}
                for v in a["versions"]]
    return {"pn": a["pn"], "name": a["name"], "created_at": a["created_at"],
            "part_col": a["part_col"], "versions": versions}


@api.patch("/assemblies/{pn}")
def update_assembly(pn: str, body: AssemblyUpdate, user: dict = Depends(auth.require_editor)):
    try:
        result = store.update_assembly(pn, body.pn, body.name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.record("update_assembly", result["pn"], f"{pn} -> {result['pn']} · {result['name']}")
    return result


@api.delete("/assemblies/{pn}")
def delete_assembly(pn: str, user: dict = Depends(auth.require_editor)):
    if not store.delete_assembly(pn):
        raise HTTPException(404, "Assembly not found")
    audit.record("delete_assembly", pn, "deleted")
    return {"deleted": pn}


@api.post("/assemblies/{pn}/versions")
async def upload_version(pn: str, file: UploadFile = File(...), label: str = Form(""),
                          user: dict = Depends(auth.require_editor)):
    if not store.get_assembly(pn):
        raise HTTPException(404, "Assembly not found")
    data = await file.read()
    try:
        headers, rows, part_col = parser.parse_file(data, file.filename)
    except Exception as e:
        raise HTTPException(400, f"Could not parse file: {e}")
    try:
        v = store.add_version(pn, label, file.filename, headers, part_col, rows, data)
    except ValueError as e:
        raise HTTPException(409, str(e))
    audit.record("upload_version", pn, f"V{v} · {file.filename} · {len(rows)} rows")
    return {"v": v, "row_count": len(rows), "part_col": part_col}


@api.delete("/assemblies/{pn}/versions/{v}")
def delete_version(pn: str, v: int, user: dict = Depends(auth.require_editor)):
    try:
        store.delete_version(pn, v)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.record("delete_version", pn, f"V{v} deleted")
    return {"deleted": v}


@api.get("/assemblies/{pn}/versions/{v}")
def get_version(pn: str, v: int, user: dict = Depends(auth.current_user)):
    ver = store.get_version(pn, v)
    if not ver:
        raise HTTPException(404, "Version not found")
    return ver


@api.get("/assemblies/{pn}/versions/{v}/download")
def download_version(pn: str, v: int, user: dict = Depends(auth.current_user)):
    ver = store.get_version(pn, v)
    if not ver:
        raise HTTPException(404, "Version not found")

    url = store.get_version_file_url(pn, v)
    if url is not None:
        return RedirectResponse(url)

    # Legacy versions uploaded before S3 storage was added
    raw = store.get_version_file(pn, v)
    if raw is None:
        raise HTTPException(404, "No file stored for this version")
    file_name = ver.get("file_name") or f"{pn}_v{v}.bin"
    if file_name.endswith((".xlsx", ".xls")):
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif file_name.endswith(".csv"):
        media_type = "text/csv"
    else:
        media_type = "application/octet-stream"
    return Response(
        content=raw,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


@api.get("/assemblies/{pn}/diff")
def get_diff(pn: str, base: int, target: int, user: dict = Depends(auth.current_user)):
    prev = store.get_version(pn, base)
    cur = store.get_version(pn, target)
    if not prev or not cur:
        raise HTTPException(404, "Version(s) not found")
    return diffmod.diff_versions(prev, cur)


@api.post("/assemblies/{pn}/rollback")
def rollback(pn: str, body: RollbackRequest, user: dict = Depends(auth.require_editor)):
    src = store.get_version(pn, body.v)
    if not src:
        raise HTTPException(404, "Version not found")
    nv = store.add_version(pn, f"Restored from V{body.v}", src["file_name"],
                           list(src["headers"]), src["part_col"],
                           copy.deepcopy(src["rows"]))
    audit.record("rollback", pn, f"V{nv} restored from V{body.v}")
    return {"v": nv}


@api.post("/assemblies/{pn}/bom")
async def upload_bom(pn: str, file: UploadFile = File(...), user: dict = Depends(auth.require_editor)):
    if not store.get_assembly(pn):
        raise HTTPException(404, "Assembly not found")
    data = await file.read()
    try:
        headers, rows, part_col = parser.parse_file(data, file.filename)
    except Exception as e:
        raise HTTPException(400, f"Could not parse BOM: {e}")
    store.set_bom(pn, headers, part_col, rows, file.filename)
    audit.record("upload_bom", pn, f"{file.filename} · {len(rows)} rows")
    return {"part_col": part_col, "row_count": len(rows)}


@api.get("/assemblies/{pn}/bom")
def get_bom(pn: str, user: dict = Depends(auth.current_user)):
    b = store.get_bom(pn)
    if not b:
        raise HTTPException(404, "No BOM uploaded")
    return b


@api.post("/all-bom")
async def upload_all_bom(file: UploadFile = File(...), user: dict = Depends(auth.require_editor)):
    data = await file.read()
    try:
        headers, rows = all_bom_parser.parse_all_bom(data, file.filename)
    except Exception as e:
        raise HTTPException(400, f"Could not parse all_bom file: {e}")
    store.set_all_bom(headers, rows, file.filename)
    audit.record("upload_all_bom", None, f"{file.filename} · {len(rows)} rows")
    return {"file_name": file.filename, "row_count": len(rows)}


@api.get("/all-bom/status")
def all_bom_status(user: dict = Depends(auth.current_user)):
    status = store.get_all_bom_status()
    if not status:
        raise HTTPException(404, "No all_bom dataset uploaded")
    return status


@api.get("/assemblies/{pn}/bom/generated")
def get_generated_bom(pn: str, user: dict = Depends(auth.current_user)):
    dataset = store.get_all_bom()
    if not dataset:
        raise HTTPException(404, "No all_bom dataset uploaded")
    try:
        return bom_generator.generate_bom_for_pn(pn, dataset["headers"], dataset["rows"])
    except bom_generator.BomGenerationError as e:
        raise HTTPException(404, str(e))


@api.get("/assemblies/{pn}/validate")
def validate(pn: str, v: int, user: dict = Depends(auth.current_user)):
    ver = store.get_version(pn, v)
    if not ver:
        raise HTTPException(404, "Version not found")

    b = store.get_bom(pn)
    source = "manual"
    if not b:
        dataset = store.get_all_bom()
        if not dataset:
            raise HTTPException(
                404,
                "No BOM available — upload a master all_bom dataset or a manual BOM for this assembly",
            )
        try:
            b = bom_generator.generate_bom_for_pn(pn, dataset["headers"], dataset["rows"])
        except bom_generator.BomGenerationError as e:
            raise HTTPException(404, str(e))
        source = "generated"

    result = bommod.validate(ver, b)
    audit.record("validate", pn,
                  f"V{v} vs {source} BOM · {'PASS' if result['passed'] else 'FAIL'}")
    return result


@api.get("/search")
def search(q: str, user: dict = Depends(auth.current_user)):
    return store.search_parts(q)


@api.get("/audit")
def audit_log(pn: str = None, user: dict = Depends(auth.current_user)):
    return audit.entries(pn)


app.include_router(api)


# ── Static SPA (built React bundle) ───────────────────────────────────────────
# The Vite build (base=/quote_vault/) emits index.html + an assets/ folder that
# the Dockerfile copies to backend/static. nginx strips /quote_vault, so the
# container sees /assets/... and unprefixed page routes. The catch-all MUST be
# registered last — every /api/* and /health route above already takes
# precedence over it.
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}")
    async def spa(full_path: str) -> FileResponse:
        candidate = STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(STATIC_DIR / "index.html")
