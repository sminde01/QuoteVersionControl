import { useState } from "react";
import * as api from "../api.js";

export default function PartSearchView() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  function runSearch(value) {
    setQ(value);
    if (!value) {
      setHits(null);
      return;
    }
    setLoading(true);
    api
      .partSearch(value)
      .then((res) => {
        setHits(res);
        setError(null);
        setLoading(false);
      })
      .catch((e) => {
        setError(e.message);
        setHits(null);
        setLoading(false);
      });
  }

  return (
    <div>
      <h1 className="page">Part Search</h1>
      <p className="page-sub">Search for parts across all assemblies and versions.</p>

            <div style={{ display: "flex", maxWidth: 480 }}>
        <div className="search" style={{ flex: 1 }}>
          <span className="ic">🔎</span>
          <input
            placeholder="Enter part number…"
            value={q}
            onChange={(e) => runSearch(e.target.value)}
          />
        </div>
      </div>

      {error && <p className="error">{error}</p>}
      {loading && <p className="page-sub">Searching…</p>}

      {hits && !loading && (
        <div style={{ marginTop: 20 }}>
          <p className="page-sub">{hits.length} result(s)</p>
          {hits.length === 0 && <div className="empty">No results for "{q}"</div>}
          {hits.length > 0 && (
            <table className="sheet-table" style={{ marginTop: 10 }}>
              <thead>
                <tr>
                  <th>Part No</th>
                  <th>Assembly</th>
                  <th>Version</th>
                  <th>Description</th>
                  <th>Tooling</th>
                  <th>Net RMC</th>
                  <th>Bought Out</th>
                  <th>Total Cost</th>
                </tr>
              </thead>
              <tbody>
                {hits.map((h, i) => (
                  <tr key={i}>
                    <td className="mono">{h.part_no}</td>
                    <td>{h.pn}</td>
                    <td>V{h.v}</td>
                    <td>{h.description || "—"}</td>
                    <td>{h.tooling || "—"}</td>
                    <td>{h.net_rmc || "—"}</td>
                    <td>{h.bought_out_rate || "—"}</td>
                    <td>{h.total_cost || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}