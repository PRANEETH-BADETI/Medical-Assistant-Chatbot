import { Link } from 'react-router-dom'

export function HealthMetrics({data}) {
  const totals=[['Reports in your history',data.reports],['Extracted results',data.results],['Outside printed range',(data.above||0)+(data.below||0)],['Reports processing',data.processing]]
  return <dl className="activity-counts" aria-label="Report and lab metrics">{totals.map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value??'Unavailable'}</dd></div>)}</dl>
}

export function HealthOverview({ data }) {
  const total = data.results || 0
  const within = total ? 100 * (data.within || 0) / total : 0
  const outside = total ? 100 * ((data.above || 0) + (data.below || 0)) / total : 0
  return <>
    <div className="dashboard-grid results-grid">
    <section className="panel section">
      <p className="eyebrow">ACROSS YOUR REPORTS</p><h2>Your results at a glance</h2><p>Counts include historical readings, compared with each report's printed range.</p>
      <div className="range-distribution">
        <div className="range-donut" role="img" aria-label={`${total} results, ${data.within || 0} within range, ${(data.above || 0) + (data.below || 0)} outside range`}
          style={{ background: `conic-gradient(#278b75 0 ${within}%, #be7818 ${within}% ${within + outside}%, #8b99a5 ${within + outside}% 100%)` }}>
          <span><strong>{total}</strong>Results</span>
        </div>
        <dl className="range-legend">
          <div><dt>Within report range</dt><dd>{data.within || 0}</dd></div>
          <div><dt>Outside report range</dt><dd>{(data.above || 0) + (data.below || 0)}</dd></div>
          <div><dt>Range unavailable or uncertain</dt><dd>{data.unclassified || 0}</dd></div>
        </dl>
      </div>
    </section>
    <section className="panel section">
      <p className="eyebrow">WORTH A CONVERSATION</p><h2>Results to discuss</h2><p>Outside a printed range does not establish a diagnosis.</p>
      {data.findings?.length ? <ul className="row-list">{data.findings.slice(0,5).map(row => {
        const values = row.correction || row.extracted
        return <li key={row.id}>
          <Link className="list-row" to={'/records/' + row.document_id + '?page=' + row.page + '#page-' + row.page}>
            <span className="row-name">
              <strong>{values.name} · {values.value} {values.unit}</strong>
              <small>Printed range {values.reference} · {values.range_flag} · {row.filename}</small>
            </span>
            {row.correction && <span className="badge badge-ready">Patient correction</span>}
          </Link>
        </li>
      })}</ul> : <p>No reliable out-of-range values are available.</p>}
    </section>
    </div>
  </>
}
