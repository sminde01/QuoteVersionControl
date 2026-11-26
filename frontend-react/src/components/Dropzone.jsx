import { useRef, useState } from "react";
import * as api from "../api.js";
import { UploadIcon } from "./Icons.jsx";

export default function Dropzone({ pn, showLabelField, big, onDone }) {
  const [label, setLabel] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const inputRef = useRef(null);

  async function handleFile(file) {
    if (!file || busy) return;
    setStatus(`Reading ${file.name}…`);
    setBusy(true);
    setErr(null);
    try {
      const res = await api.uploadVersion(pn, file, label.trim());
      onDone(res);
    } catch (e) {
      setErr(e.message);
      setStatus("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      {showLabelField && (
        <div className="field">
          <label>Version label</label>
          <input
            placeholder="e.g. Supplier Revision B"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
        </div>
      )}
      <div
        className={`drop${dragOver ? " over" : ""}`}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          setDragOver(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          handleFile(e.dataTransfer.files[0]);
        }}
      >
        <div className="drop-icon">
          <UploadIcon size={24} />
        </div>
        <h3>{big ? "Upload the first quote file" : "Drop your edited file here"}</h3>
        <p>.xls, .xlsx or .csv — {big ? "this becomes V1." : "committed as the next version."}</p>
        {status && <div className="fname">{status}</div>}
      </div>
      <input
        ref={inputRef}
        type="file"
        accept=".xls,.xlsx,.csv"
        style={{ display: "none" }}
        onChange={(e) => handleFile(e.target.files[0])}
        disabled={busy}
      />
      {err && <p className="error">{err}</p>}
    </div>
  );
}
