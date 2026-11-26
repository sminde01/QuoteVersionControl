import { useState } from "react";
import * as api from "../api.js";

export default function SearchView() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState(null);
  const [error, setError] = useState(null);

  function runSearch(value) {
    setQ(value);
    if (!value) {
      setHits(null);
      return;
    }
    api
      .search(value)
      .then((res) => {
        setHits(res);
        setError(null);
      })
      .catch((e) => setError(e.message));
  }

  return (
    <div>
      <h1 className="page">Search parts</h1>
      <p className="page-sub">Search across every assembly, version, and cell value.</p>

      <div className="search" style={{ maxWidth: 480 }}>
        <span className="ic">🔎</span>
        <input
          placeholder="Enter part number or any cell value…"
          value={q}
          onChange={(e) => runSearch(e.target.value)}
        />
      </div>

      {error && <p className="error">{error}</p>}

      {hits && (
        <div style={{ marginTop: 20 }}>
          <p className="page-sub">{hits.length} result(s)</p>
          {hits.length === 0 && <div className="empty">No results for {q}</div>}
          {hits.slice(0, 100).map((h, i) => (
            <div className="card" style={{ padding: 14, marginBottom: 10 }} key={i}>
              <div>
                <span className="pn mono">{h.part}</span> — {h.assembly} · V{h.version}
              </div>
              <table className="sheet-table" style={{ marginTop: 10 }}>
                <thead>
                  <tr>
                    {Object.keys(h.cells).map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    {Object.keys(h.cells).map((k) => (
                      <td key={k}>{h.cells[k]}</td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
