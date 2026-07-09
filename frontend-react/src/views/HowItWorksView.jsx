export default function HowItWorksView() {
  return (
    <div style={{ fontSize: 16 }}>
      <h1 className="page">How it works?</h1>
      <p className="page-sub" style={{ fontSize: 15.5 }}></p>

      <div className="card" style={{ padding: 24, width: "100%", marginBottom: 16 }}>
        <b style={{ fontSize: 15.5 }}>Rules to Follow (compulsory)</b>
        <ul style={{ lineHeight: 2, paddingLeft: 22, margin: "10px 0 0", fontSize: 15.5 }}>
          <li>Upload full quotes for comparison — partial or trimmed sheets will produce unreliable diffs.</li>
          <li>Data must be in horizontal quote format — one row per part, with fields laid out as columns.</li>
          <li>One quote per file — no multi-sheet quotes; only the first sheet is read.</li>
        </ul>
      </div>

      <div className="card" style={{ padding: 24, width: "100%" }}>
        <ol style={{ lineHeight: 2, paddingLeft: 22, margin: 0, fontSize: 15.5 }}>
          <li>
            <b>Create an assembly</b> — give it a number and name. It becomes a repository that
            holds every version of that quote.
          </li>
          <li>
            <b>Upload the first file</b> — your Excel quote becomes V1. The first sheet is
            previewed as a grid.
          </li>
          <li>
            <b>Edit in Excel on your machine</b> — make changes locally in the tool you already
            use; nothing to learn.
          </li>
          <li>
            <b>Upload the edited file</b> — it becomes the next version. The Diff tab highlights
            every changed cell, matching rows by Part No: changed cells turn amber, added rows
            green, removed rows red.
          </li>
          <li>
            <b>Roll back anytime</b> — restore an earlier version; it is re-committed as a new
            version so history is never lost.
          </li>
        </ol>
      </div>
    </div>
  );
}
