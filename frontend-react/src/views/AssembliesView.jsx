import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import * as api from "../api.js";
import Modal from "../components/Modal.jsx";
import { useToast } from "../components/Toast.jsx";
import { useAuth } from "../auth.jsx";
import { fmtDate, fmtDateTime } from "../utils.js";
import { ChevronRightIcon, PackageIcon, PencilIcon, PlusIcon, SearchIcon, TrashIcon, UploadIcon } from "../components/Icons.jsx";
import { trackEvent } from "../ga.js";

export default function AssembliesView() {
  const { isEditor } = useAuth();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [q, setQ] = useState("");
  const [showModal, setShowModal] = useState(false);
  const [pn, setPn] = useState("");
  const [name, setName] = useState("");
  const [createError, setCreateError] = useState(null);
  const [editTarget, setEditTarget] = useState(null);
  const [editPn, setEditPn] = useState("");
  const [editName, setEditName] = useState("");
  const [editError, setEditError] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();

  function load() {
    setLoading(true);
    api
      .listAssemblies()
      .then((data) => {
        setItems(data);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }

  useEffect(load, []);

  async function handleCreate() {
    const trimmed = pn.trim();
    if (!trimmed) {
      setCreateError("Enter an assembly number.");
      return;
    }
    try {
      await api.createAssembly(trimmed, name.trim() || "(unnamed)");
      trackEvent("create_assembly", { pn: trimmed });
      toast(`Created ${trimmed}`);
      setShowModal(false);
      setPn("");
      setName("");
      setCreateError(null);
      navigate(`/repo/${trimmed}`);
    } catch (e) {
      setCreateError(e.message);
    }
  }

  function openEdit(a) {
    setEditTarget(a);
    setEditPn(a.pn);
    setEditName(a.name);
    setEditError(null);
  }

  async function handleUpdate() {
    const trimmedPn = editPn.trim();
    if (!trimmedPn) {
      setEditError("Enter an assembly number.");
      return;
    }
    try {
      const res = await api.updateAssembly(editTarget.pn, {
        pn: trimmedPn,
        name: editName.trim(),
      });
      trackEvent("update_assembly", { old_pn: editTarget.pn, pn: res.pn });
      toast(`Updated ${res.pn}`);
      setEditTarget(null);
      load();
    } catch (e) {
      setEditError(e.message);
    }
  }

  async function handleDelete() {
    const pn = deleteTarget.pn;
    setDeleteBusy(true);
    try {
      await api.deleteAssembly(pn);
      trackEvent("delete_assembly", { pn });
      toast(`Deleted ${pn}`);
      setDeleteTarget(null);
      load();
    } catch (e) {
      toast(e.message);
    } finally {
      setDeleteBusy(false);
    }
  }

  const filtered = q
    ? items.filter(
        (a) =>
          a.pn.toLowerCase().includes(q.toLowerCase()) ||
          a.name.toLowerCase().includes(q.toLowerCase())
      )
    : items;

  return (
    <div>
      <h1 className="page">Assemblies</h1>
      <p className="page-sub">
        Each assembly is a repository. Upload a quote file to add the next version; changed cells
        are highlighted against the previous one.
      </p>

      {/* Master BOM dataset / BOM validation — disabled for first version
      <MasterBomPanel />
      */}

      <div className="topbar">
        <div className="search">
          <SearchIcon size={15} />
          <input
            placeholder="Search assembly number or name…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        {isEditor && (
          <button className="btn" onClick={() => setShowModal(true)}>
            <PlusIcon /> New Assembly
          </button>
        )}
      </div>

      {loading && <p className="page-sub">Loading…</p>}
      {error && <p className="error">{error}</p>}

      {!loading && filtered.length === 0 && (
        <div className="empty">
          {isEditor ? (
            <>
              No assemblies yet. Click <b>New Assembly</b> to create your first repository, then
              upload a quote file.
            </>
          ) : (
            "No assemblies yet."
          )}
        </div>
      )}

      {!loading && filtered.length > 0 && (
        <div className="repos">
          {filtered.map((a) => (
            <div className="repo" key={a.pn} onClick={() => navigate(`/repo/${a.pn}`)}>
              <span className="ico"><PackageIcon size={22} /></span>
              <div className="repo-body">
                <div className="rh">
                  <span className="pn mono">{a.pn}</span>
                  {a.latest_version && (
                    <span className="tag brand">Latest V{a.latest_version}</span>
                  )}
                </div>
                <div className="nm">{a.name}</div>
                <div className="foot">
                  <span>
                    <b>{a.version_count}</b> version{a.version_count !== 1 ? "s" : ""}
                  </span>
                  {a.latest_date && <span>{fmtDate(a.latest_date)}</span>}
                  {!a.latest_version && (
                    <span className="tag muted">empty — upload a file</span>
                  )}
                </div>
              </div>
              {isEditor && (
                <div className="repo-actions" onClick={(e) => e.stopPropagation()}>
                  <button className="btn ghost sm icon" title="Edit assembly" onClick={() => openEdit(a)}>
                    <PencilIcon size={14} />
                  </button>
                  <button className="btn ghost sm icon" title="Delete assembly" onClick={() => setDeleteTarget(a)}>
                    <TrashIcon size={14} />
                  </button>
                </div>
              )}
              <span className="repo-chevron"><ChevronRightIcon size={18} /></span>
            </div>
          ))}
        </div>
      )}

      <Modal open={showModal} onClose={() => setShowModal(false)}>
        <h3>Create a new assembly</h3>
        <div className="field">
          <label>Assembly number</label>
          <input
            placeholder="e.g. 552970100200"
            value={pn}
            onChange={(e) => setPn(e.target.value)}
            autoFocus
          />
          <div className="hint">This is the repository identifier.</div>
        </div>
        <div className="field">
          <label>Assembly name</label>
          <input
            placeholder="e.g. Hydraulic Manifold Assembly"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        {createError && <p className="error">{createError}</p>}
        <div className="actions">
          <button className="btn ghost" onClick={() => setShowModal(false)}>
            Cancel
          </button>
          <button className="btn" onClick={handleCreate}>
            Create assembly
          </button>
        </div>
      </Modal>

      <Modal open={!!editTarget} onClose={() => setEditTarget(null)}>
        <h3>Edit assembly</h3>
        <div className="field">
          <label>Assembly number</label>
          <input value={editPn} onChange={(e) => setEditPn(e.target.value)} autoFocus />
          <div className="hint">Renaming moves all versions and files to the new number.</div>
        </div>
        <div className="field">
          <label>Assembly name</label>
          <input value={editName} onChange={(e) => setEditName(e.target.value)} />
        </div>
        {editError && <p className="error">{editError}</p>}
        <div className="actions">
          <button className="btn ghost" onClick={() => setEditTarget(null)}>
            Cancel
          </button>
          <button className="btn" onClick={handleUpdate}>
            Save changes
          </button>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)}>
        <h3>Delete {deleteTarget?.pn}?</h3>
        <p className="page-sub">
          This permanently deletes all versions, files, and history for this assembly from the
          database and file storage. This cannot be undone.
        </p>
        <div className="actions">
          <button className="btn ghost" onClick={() => setDeleteTarget(null)} disabled={deleteBusy}>
            Cancel
          </button>
          <button className="btn danger" onClick={handleDelete} disabled={deleteBusy}>
            {deleteBusy ? "Deleting…" : "Delete"}
          </button>
        </div>
      </Modal>
    </div>
  );
}

function MasterBomPanel() {
  const [status, setStatus] = useState(null);
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const inputRef = useRef(null);
  const toast = useToast();

  function loadStatus() {
    api
      .getAllBomStatus()
      .then(setStatus)
      .catch(() => setStatus(null))
      .finally(() => setChecked(true));
  }

  useEffect(loadStatus, []);

  async function handleFile(file) {
    if (!file || busy) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api.uploadAllBom(file);
      toast(`Master BOM saved · ${res.row_count} rows`);
      loadStatus();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" style={{ padding: 16, marginBottom: 16 }}>
      <div className="topbar" style={{ marginBottom: 0 }}>
        <div>
          <h3 style={{ margin: 0 }}>Master BOM dataset</h3>
          {checked && status && (
            <p className="page-sub" style={{ margin: "4px 0 0" }}>
              {status.file_name} · {status.row_count} rows · updated {fmtDateTime(status.uploaded_at)}
            </p>
          )}
          {checked && !status && (
            <p className="page-sub" style={{ margin: "4px 0 0" }}>
              No all_bom dataset uploaded yet — assembly BOMs can't be auto-generated until one is.
            </p>
          )}
        </div>
        <button className="btn ghost" onClick={() => inputRef.current?.click()} disabled={busy}>
          <UploadIcon /> {busy ? "Uploading…" : status ? "Replace all_bom file" : "Upload all_bom file"}
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".xls,.xlsx,.csv"
          style={{ display: "none" }}
          onChange={(e) => handleFile(e.target.files[0])}
        />
      </div>
      {err && <p className="error">{err}</p>}
    </div>
  );
}
