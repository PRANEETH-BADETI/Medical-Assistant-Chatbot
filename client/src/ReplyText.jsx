function cells(line) {
  return line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim())
}

function safeInline(text) {
  return text.split(/(\*\*[^*\n]+\*\*)/).map((part, index) =>
    part.startsWith('**') && part.endsWith('**')
      ? <strong key={index}>{part.slice(2, -2)}</strong>
      : part)
}

export function ReplyText({ text }) {
  return <div className="reply-text">{text.split(/\n\n+/).map((block, index) => {
    const lines = block.split('\n')
    if (lines.length > 2 && lines[0].includes('|') && cells(lines[1]).every(cell => /^:?-{3,}:?$/.test(cell))) {
      const headers = cells(lines[0])
      const rows = lines.slice(2).map(cells)
      if (rows.every(row => row.length === headers.length)) return <div className="reply-table" key={index}>
        <table>
          <thead><tr>{headers.map((name, col) => <th key={col} scope="col">{safeInline(name)}</th>)}</tr></thead>
          <tbody>{rows.map((row, rowNumber) => <tr key={rowNumber}>
            {row.map((value, col) => <td key={col}>{safeInline(value)}</td>)}
          </tr>)}</tbody>
        </table>
      </div>
    }
    const heading = /^#{1,4} +(.+)$/.exec(lines[0])
    if (heading) return <section key={index}>
      <h4>{safeInline(heading[1])}</h4>
      {lines.length > 1 && <p>{safeInline(lines.slice(1).join('\n'))}</p>}
    </section>
    return <p key={index}>{safeInline(block)}</p>
  })}</div>
}
