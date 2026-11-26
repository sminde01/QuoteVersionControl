export default function ExcelGrid({ headers, rows, caption }) {
  return (
    <>
      <div className="gridwrap">
        <table className="xl">
          <thead>
            <tr>
              <th className="corner"></th>
              {headers.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, ri) => (
              <tr key={ri}>
                <td className="rownum">{ri + 1}</td>
                {headers.map((h) => (
                  <td key={h}>{row[h]}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {caption && <p className="grid-caption">{caption}</p>}
    </>
  );
}
