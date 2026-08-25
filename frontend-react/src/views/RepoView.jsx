import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import * as api from "../api.js";
import Modal from "../components/Modal.jsx";
import Dropzone from "../components/Dropzone.jsx";
import ExcelGrid from "../components/ExcelGrid.jsx";
import { useToast } from "../components/Toast.jsx";
import { useAuth } from "../auth.jsx";
import { fmtDateTime } from "../utils.js";
import { UploadIcon, DownloadIcon, TrashIcon, DiffIcon, HistoryIcon, TableIcon, RollbackIcon, PencilIcon } from "../components/Icons.jsx";
import { trackEvent } from "../ga.js";

export default function RepoView() {
  const { pn } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const { isEditor } = useAuth();

  const [assembly, setAssembly] = useState(null);
  const [error, setError] = useState(null);
  const [tab, setTab] = useState("history");
  const [diffPreset, setDiffPreset] = useState(null);

  const [uploadOpen, setUploadOpen] = useState(false);
  const [rollbackTarget, setRollbackTarget] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);

  const [editOpen, setEditOpen] = useState(false);
  const [editPn, setEditPn] = useState("");
  const [editName, setEditName] = useState("");
  const [editError, setEditError] = useState(null);

  function load() {
    api
      .getAssembly(pn)
      .then((a) => {
        setAssembly(a);
        setError(null);
      })
      .catch((e) => setError(e.message));
  }

  useEffect(load, [pn]);

  if (error) {
    return (
      <div>
        <div className="crumbs">
          <a onClick={() => navigate("/")}>Assemblies</a>
        </div>
        <p className="error">{error}</p>
      </div>
    );
  }
  if (!assembly) return <p className="page-sub">Loading…</p>;

  const versions = assembly.versions;
  const n = versions.length;
  const last = versions[n - 1];

  function openDiffFor(v) {
    setDiffPreset({ base: Math.max(1, v - 1), target: v });
    setTab("diff");
    trackEvent("view_diff", { pn, base: Math.max(1, v - 1), target: v });
  }

  function changeTab(t) {
    setTab(t);
    trackEvent("view_tab", { pn, tab: t });
  }

  async function handleRollback(v) {
    try {
      const res = await api.rollback(pn, v);
      trackEvent("rollback_version", { pn, from_v: v, to_v: res.v });
      toast(`Rolled back — created V${res.v} from V${v}`);
      setRollbackTarget(null);
      load();
    } catch (e) {
      toast(e.message);
      setRollbackTarget(null);
    }
  }

  async function handleDelete(v) {
    try {
      await api.deleteVersion(pn, v);
      trackEvent("delete_version", { pn, v });
      toast(`V${v} deleted`);
      setDeleteTarget(null);
      load();
    } catch (e) {
      toast(e.message);
      setDeleteTarget(null);
    }
  }

  function openEdit() {
    setEditPn(assembly.pn);
    setEditName(assembly.name);
    setEditError(null);
    setEditOpen(true);
  }

  async function handleUpdate() {
    const trimmedPn = editPn.trim();
    if (!trimmedPn) {
      setEditError("Enter an assembly number.");
      return;
    }
    try {
      const res = await api.updateAssembly(pn, {
        pn: trimmedPn,
        name: editName.trim(),
      });
      trackEvent("update_assembly", { old_pn: pn, pn: res.pn });
      toast(`Updated ${res.pn}`);
      setEditOpen(false);
      if (res.pn !== pn) {
        navigate(`/repo/${res.pn}`, { replace: true });
      } else {
        load();
      }
    } catch (e) {
      setEditError(e.message);
    }
  }

  return (
    <div>
      <div className="crumbs">
        <a onClick={() => navigate("/")}>Assemblies</a>
        <span className="sep">/</span>
        <span className="mono">{assembly.pn}</span>
      </div>

      <div className="repo-header">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <h1 className="page mono" style={{ margin: 0 }}>
              {assembly.pn}
            </h1>
            {isEditor && (
              <button className="btn ghost sm icon" title="Edit assembly" onClick={openEdit}>
                <PencilIcon size={14} />
              </button>
            )}
          </div>
          <p className="page-sub">{assembly.name}</p>
        </div>
        <div className="pill-row">
          {last && <span className="tag muted">Latest V{last.v}</span>}
          {isEditor && (
            <button className="btn" onClick={() => setUploadOpen(true)}>
              <UploadIcon /> Upload new version
            </button>
          )}
        </div>
      </div>

      {n === 0 ? (
        <div className="card" style={{ padding: 18 }}>
          {isEditor ? (
            <Dropzone
              pn={pn}
              big
              showLabelField={false}
              onDone={(res) => {
                trackEvent("upload_version", { pn, v: res.v, row_count: res.row_count, first_version: true });
                toast(`Committed V${res.v} · ${res.row_count} rows`);
                load();
              }}
            />
          ) : (
            <p className="page-sub">No versions uploaded yet.</p>
          )}
        </div>
      ) : (
        <>
          <div className="seg">
            <button aria-pressed={tab === "history"} onClick={() => changeTab("history")}>
              <HistoryIcon /> Version History
            </button>
            <button aria-pressed={tab === "diff"} onClick={() => changeTab("diff")}>
              <DiffIcon /> Diff
            </button>
            <button aria-pressed={tab === "latest"} onClick={() => changeTab("latest")}>
              <TableIcon /> Latest Sheet
            </button>
            {/* Validate BOM — disabled for first version
            <button aria-pressed={tab === "validate"} onClick={() => setTab("validate")}>
              Validate BOM
            </button>
            */}
          </div>

          {tab === "history" && (
            <HistoryTab
              pn={pn}
              versions={versions}
              n={n}
              isEditor={isEditor}
              onViewDiff={openDiffFor}
              onRollback={setRollbackTarget}
              onDelete={setDeleteTarget}
            />
          )}
          {tab === "diff" && (
            <DiffTab pn={pn} versions={versions} n={n} partCol={assembly.part_col} preset={diffPreset} />
          )}
          {tab === "latest" && <LatestTab pn={pn} n={n} versions={versions} partCol={assembly.part_col} />}
          {/* Validate BOM — disabled for first version
          {tab === "validate" && <ValidateTab pn={pn} versions={versions} n={n} />}
          */}
        </>
      )}

      <Modal open={uploadOpen} onClose={() => setUploadOpen(false)}>
        <h3>Upload version V{n + 1}</h3>
        <Dropzone
          pn={pn}
          showLabelField
          onDone={(res) => {
            trackEvent("upload_version", { pn, v: res.v, row_count: res.row_count });
            toast(`Committed V${res.v} · ${res.row_count} rows`);
            setUploadOpen(false);
            load();
            if (res.v > 1) openDiffFor(res.v);
            else setTab("latest");
          }}
        />
      </Modal>

      <Modal open={editOpen} onClose={() => setEditOpen(false)}>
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
          <button className="btn ghost" onClick={() => setEditOpen(false)}>
            Cancel
          </button>
          <button className="btn" onClick={handleUpdate}>
            Save changes
          </button>
        </div>
      </Modal>

      <Modal open={!!rollbackTarget} onClose={() => setRollbackTarget(null)}>
        <h3>Rollback to V{rollbackTarget}?</h3>
        <p className="page-sub">
          This re-commits the contents of V{rollbackTarget} as a new version. All existing
          versions are preserved.
        </p>
        <div className="actions">
          <button className="btn ghost" onClick={() => setRollbackTarget(null)}>
            Cancel
          </button>
          <button className="btn" onClick={() => handleRollback(rollbackTarget)}>
            Confirm rollback
          </button>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)}>
        <h3>Delete V{deleteTarget}?</h3>
        <p className="page-sub">Only the latest version can be deleted. This cannot be undone.</p>
        <div className="actions">
          <button className="btn ghost" onClick={() => setDeleteTarget(null)}>
            Cancel
          </button>
          <button className="btn danger" onClick={() => handleDelete(deleteTarget)}>
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}

function HistoryTab({ pn, versions, n, isEditor, onViewDiff, onRollback, onDelete }) {
  const [stats, setStats] = useState({});

  useEffect(() => {
    let cancelled = false;
    const pairs = versions.filter((v) => v.v > 1);
    Promise.all(pairs.map((v) => api.getDiff(pn, v.v - 1, v.v).catch(() => null))).then(
      (results) => {
        if (cancelled) return;
        const map = {};
        pairs.forEach((v, i) => {
          const d = results[i];
          if (d) {
            const changed = d.rows.filter((r) => r.status === "chg").length;
            map[v.v] = { added: d.added, removed: d.removed, changed, cellChanges: d.cell_changes };
          }
        });
        setStats(map);
      }
    );
    return () => {
      cancelled = true;
    };
  }, [pn, versions]);

  return (
    <div className="timeline">
      {[...versions].reverse().map((ver) => {
        const isCur = ver.v === n;
        const s = stats[ver.v];
        return (
          <div className="tl-item" key={ver.v}>
            <div className="line"></div>
            <div className={`node${isCur ? " cur" : ""}`}></div>
            <div className="tl-card">
              <div className="top">
                <div>
                  <span className="vlabel">
                    V{ver.v} — {ver.label}
                  </span>{" "}
                  {isCur && <span className="tag brand">current</span>}
                </div>
                <div className="pill-row">
                  {ver.v > 1 && (
                    <button className="btn ghost sm" onClick={() => onViewDiff(ver.v)}>
                      <DiffIcon /> View diff
                    </button>
                  )}
                  {!isCur && isEditor && (
                    <button className="btn ghost sm" onClick={() => onRollback(ver.v)}>
                      <RollbackIcon /> Rollback
                    </button>
                  )}
                  {isCur && isEditor && (
                    <button className="btn ghost sm" onClick={() => onDelete(ver.v)}>
                      <TrashIcon /> Delete
                    </button>
                  )}
                  <a href={api.downloadVersionUrl(pn, ver.v)}>
                    <button className="btn ghost sm"><DownloadIcon /> File</button>
                  </a>
                </div>
              </div>
              <div className="meta">
                {fmtDateTime(ver.date)} · {ver.file_name} · {ver.row_count} rows
              </div>
              {ver.v === 1 ? (
                <span className="tag add" style={{ marginTop: 7, display: "inline-block" }}>
                  first version · {ver.row_count} rows
                </span>
              ) : s ? (
                <div className="stat">
                  <span className="a">+{s.added} rows</span>
                  <span className="d">−{s.removed} rows</span>
                  <span className="c">
                    ~{s.changed} rows ({s.cellChanges} cells)
                  </span>
                </div>
              ) : (
                <div className="stat page-sub">Loading diff…</div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function DiffTab({ pn, versions, n, partCol, preset }) {
  const vnums = versions.map((v) => v.v);
  const labels = Object.fromEntries(versions.map((v) => [v.v, v.label]));
  const [base, setBase] = useState(preset?.base ?? vnums[Math.max(0, n - 2)]);
  const [target, setTarget] = useState(preset?.target ?? vnums[n - 1]);
  const [diff, setDiff] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (preset) {
      setBase(preset.base);
      setTarget(preset.target);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preset]);

  useEffect(() => {
    if (n < 2 || base === target) {
      setDiff(null);
      return;
    }
    api
      .getDiff(pn, base, target)
      .then((d) => {
        setDiff(d);
        setError(null);
      })
      .catch((e) => setError(e.message));
  }, [pn, base, target, n]);

  if (n < 2) return <p className="info">Need at least two versions to compare.</p>;

  const headers = diff?.headers || [];

  const leftRows = [];
  const rightRows = [];
  const leftMeta = {};
  const rightMeta = {};
  const empty = Object.fromEntries(headers.map((h) => [h, ""]));

  if (diff) {
    diff.rows.forEach((r) => {
      const changed = new Set(r.changed || []);
      const idx = leftRows.length;
      if (r.status === "same") {
        leftRows.push(Object.fromEntries(headers.map((h) => [h, r.cur?.[h] ?? ""])));
        rightRows.push(Object.fromEntries(headers.map((h) => [h, r.cur?.[h] ?? ""])));
      } else if (r.status === "add") {
        leftRows.push({ ...empty });
        rightRows.push(Object.fromEntries(headers.map((h) => [h, r.cur?.[h] ?? ""])));
        rightMeta[idx] = { status: "add", cols: new Set() };
      } else if (r.status === "chg") {
        leftRows.push(Object.fromEntries(headers.map((h) => [h, r.prev?.[h] ?? ""])));
        rightRows.push(Object.fromEntries(headers.map((h) => [h, r.cur?.[h] ?? ""])));
        leftMeta[idx] = { status: "chg", cols: new Set() };
        rightMeta[idx] = { status: "chg", cols: changed };
      }
    });
    diff.removed_rows.forEach((r) => {
      const idx = leftRows.length;
      leftRows.push(Object.fromEntries(headers.map((h) => [h, r.prev?.[h] ?? ""])));
      rightRows.push({ ...empty });
      leftMeta[idx] = { status: "del", cols: new Set() };
    });
  }

  function rowClass(meta, idx) {
    const m = meta[idx];
    if (!m) return "";
    if (m.status === "add") return "row-add";
    if (m.status === "del") return "row-del";
    if (m.status === "chg") return "row-chg";
    return "";
  }

  function cellClass(meta, idx, header) {
    const m = meta[idx];
    if (m && m.status === "chg" && m.cols.has(header)) return "cell-chg";
    return "";
  }

  return (
    <div>
      <div className="diff-selectors">
        <div className="field">
          <label>Base version</label>
          <select value={base} onChange={(e) => setBase(Number(e.target.value))}>
            {vnums.map((v) => (
              <option key={v} value={v}>
                V{v} — {labels[v]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Target version</label>
          <select value={target} onChange={(e) => setTarget(Number(e.target.value))}>
            {vnums.map((v) => (
              <option key={v} value={v}>
                V{v} — {labels[v]}
              </option>
            ))}
          </select>
        </div>
      </div>

      {base === target && <p className="warning">Select two different versions.</p>}
      {error && <p className="error">{error}</p>}

      {diff && base !== target && (
        <>
          <div className="grid4">
            <div className="metric">
              <div className="v">{diff.rows.length}</div>
              <div className="l">Rows in target</div>
            </div>
            <div className="metric">
              <div className="v" style={{ color: "var(--add)" }}>
                +{diff.added}
              </div>
              <div className="l">Added</div>
            </div>
            <div className="metric">
              <div className="v" style={{ color: "var(--del)" }}>
                −{diff.removed}
              </div>
              <div className="l">Removed</div>
            </div>
            <div className="metric">
              <div className="v" style={{ color: "var(--chg)" }}>
                {diff.cell_changes}
              </div>
              <div className="l">Cells changed</div>
            </div>
          </div>

          <div className="diff-columns">
            <div className="diff-col">
              <p className="page-sub">
                <strong>Base — V{base}</strong> · {labels[base]}
              </p>
              <DiffTable
                headers={headers}
                rows={leftRows}
                meta={leftMeta}
                rowClass={rowClass}
                cellClass={cellClass}
              />
            </div>
            <div className="diff-col">
              <p className="page-sub">
                <strong>Target — V{target}</strong> · {labels[target]}
              </p>
              <DiffTable
                headers={headers}
                rows={rightRows}
                meta={rightMeta}
                rowClass={rowClass}
                cellClass={cellClass}
              />
            </div>
          </div>
          <div className="legend">
            <span>
              <i className="sw a"></i> Added
            </span>
            <span>
              <i className="sw cr"></i> Changed row
            </span>
            <span>
              <i className="sw cc"></i> Changed cell
            </span>
            <span>
              <i className="sw d"></i> Removed
            </span>
            <span>matched on {partCol}</span>
          </div>
        </>
      )}
    </div>
  );
}

function DiffTable({ headers, rows, meta, rowClass, cellClass }) {
  return (
    <div className="gridwrap">
      <table className="sheet-table">
        <thead>
          <tr>
            {headers.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => (
            <tr key={idx} className={rowClass(meta, idx)}>
              {headers.map((h) => (
                <td key={h} className={cellClass(meta, idx, h)}>
                  {row[h]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const ISSUE_COLORS = {
  "Missing in quote": "row-del",
  "Missing in BOM": "row-add",
  "Qty mismatch": "row-chg",
};

function ValidateTab({ pn, versions, n }) {
  const vnums = versions.map((v) => v.v);
  const labels = Object.fromEntries(versions.map((v) => [v.v, v.label]));
  const [vsel, setVsel] = useState(n);
  const [res, setRes] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    setError(null);
    api
      .validate(pn, vsel)
      .then((r) => {
        setRes(r);
        setError(null);
      })
      .catch((e) => {
        setRes(null);
        setError(e.message);
      })
      .finally(() => setLoading(false));
  }, [pn, vsel]);

  const issues = res
    ? [
        ...res.missing.map((r) => ({
          part: r.part,
          issue: "Missing in quote",
          bomQty: r.bom_qty ?? "",
          quoteQty: "",
        })),
        ...res.extra.map((r) => ({
          part: r.part,
          issue: "Missing in BOM",
          bomQty: "",
          quoteQty: "",
        })),
        ...res.qty_mismatch.map((r) => ({
          part: r.part,
          issue: "Qty mismatch",
          bomQty: r.bom_qty,
          quoteQty: r.quote_qty,
        })),
      ]
    : [];

  return (
    <div>
      <div className="field" style={{ maxWidth: 320 }}>
        <label>Validate version</label>
        <select value={vsel} onChange={(e) => setVsel(Number(e.target.value))}>
          {vnums.map((v) => (
            <option key={v} value={v}>
              V{v} — {labels[v]}
            </option>
          ))}
        </select>
      </div>

      {loading && <p className="page-sub">Validating…</p>}
      {error && <p className="error">{error}</p>}

      {res && (
        <>
          {res.passed ? (
            <p className="success">✅ All parts match the BOM</p>
          ) : (
            <p className="error">❌ Discrepancies found — see table below</p>
          )}

          <div className="grid4">
            <div className="metric">
              <div className="v">{res.bom_parts}</div>
              <div className="l">BOM parts</div>
            </div>
            <div className="metric">
              <div className="v" style={{ color: "var(--del)" }}>
                {res.missing.length}
              </div>
              <div className="l">Missing in quote</div>
            </div>
            <div className="metric">
              <div className="v" style={{ color: "var(--add)" }}>
                {res.extra.length}
              </div>
              <div className="l">Missing in BOM</div>
            </div>
            <div className="metric">
              <div className="v" style={{ color: "var(--chg)" }}>
                {res.qty_mismatch.length}
              </div>
              <div className="l">Qty mismatch</div>
            </div>
          </div>

          {issues.length > 0 && (
            <div className="gridwrap">
              <table className="sheet-table">
                <thead>
                  <tr>
                    <th>Part No</th>
                    <th>Issue</th>
                    <th>BOM Qty</th>
                    <th>Quote Qty</th>
                  </tr>
                </thead>
                <tbody>
                  {issues.map((r, i) => (
                    <tr key={i} className={ISSUE_COLORS[r.issue] || ""}>
                      <td>{r.part}</td>
                      <td>{r.issue}</td>
                      <td>{r.bomQty}</td>
                      <td>{r.quoteQty}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function LatestTab({ pn, n, versions, partCol }) {
  const [ver, setVer] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!versions.length) return;
    api
      .getVersion(pn, n)
      .then((v) => {
        setVer(v);
        setError(null);
      })
      .catch((e) => setError(e.message));
  }, [pn, n, versions.length]);

  if (error) return <p className="error">{error}</p>;
  if (!ver) return <p className="page-sub">Loading…</p>;

  const records = ver.rows.map((r) =>
    Object.fromEntries(ver.headers.map((h) => [h, r.cells?.[h] ?? ""]))
  );

  return (
    <div>
      <p className="page-sub">
        V{n} — {ver.label} · {ver.date.slice(0, 10)} · {ver.rows.length} rows
      </p>
      <ExcelGrid
        headers={ver.headers}
        rows={records}
        caption={`First sheet of ${ver.file_name} · rows matched on ${partCol}.`}
      />
    </div>
  );
}
