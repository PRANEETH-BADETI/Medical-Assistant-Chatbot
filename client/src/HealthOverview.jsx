import { Link } from 'react-router-dom'

const labels = {
  unknown: 'Unclassified', lab_report: 'Lab reports', radiology_report: 'Written imaging reports',
  prescription: 'Prescriptions', consultation_note: 'Consultation notes', discharge_note: 'Discharge notes',
  imaging_film: 'Imaging films', unreadable: 'Unreadable reports',
}

export function HealthOverview({ data }) {
  const totals = [
    ['Medical records', data.reports], ['Extracted test results', data.results],
    ['Outside report range', (data.above || 0) + (data.below || 0)], ['Processing', data.processing],
  ]
  const categories = Object.entries(data.categories || {}).sort((left, right) => right[1] - left[1])
  const categorized = categories.reduce((total, [, count]) => total + count, 0)
  const summary = data.latest_summary
  const total = data.results || 0
  const within = total ? 100 * (data.within || 0) / total : 0
  const outside = total ? 100 * ((data.above || 0) + (data.below || 0)) / total : 0
  return <>
    <dl className="activity-counts" aria-label="Report and lab metrics">
      {totals.map(([label, number]) => <div className="panel" key={label}><dt>{label}</dt><dd>{number ?? '—'}</dd></div>)}
    </dl>
    <section className="panel section">
      <h2>Results over time</h2>
      <p>Comparable results grouped by test name and exact unit. Dates come from reports. A change alone does not establish its cause.</p>
      {data.trends?.series?.length ? data.trends.series.map(series => {
        const values = series.points.map(p => p.numeric)
        const low = Math.min(...values), high = Math.max(...values)
        const span = high - low || 1
        return <div key={series.name + series.unit} className="trend-series">
          <h3>{series.name} <small>{series.unit} ? {series.direction}</small></h3>
          <svg viewBox="0 0 500 100" role="img" aria-label={`${series.name} over time; see dated values below`} style={{width:'100%',maxWidth:600,height:100}}>
            <polyline fill="none" stroke="#278b75" strokeWidth="3" points={series.points.map((p,i) => `${20+i*460/Math.max(1,values.length-1)},${80-(p.numeric-low)*60/span}`).join(' ')} />
          </svg>
          <ul>{series.points.map(p => <li key={p.document_id + p.value}>
            <Link to={'/records/' + p.document_id + '?page=' + p.page}>{p.date} ? {p.value} {series.unit}</Link>
            {' ? '}{p.flag || 'Range unavailable'}{p.reference && ` ? Report range ${p.reference}`}
          </li>)}</ul>
        </div>
      }) : <p>Upload results for the same test and unit on at least two different dates to see a trend.</p>}
      {!!data.trends?.excluded && <small>{data.trends.excluded} undated, uncertain or nonnumeric results are excluded.</small>}
    </section>
    <div className="dashboard-grid">
      <section className="panel section">
        <h2>Latest report explanation</h2>
        {summary ? <>
          <p className="report-summary">{summary.text}</p>
          <Link to={'/records/' + summary.document_id}>{summary.filename}</Link>
        </> : <p>No AI report explanation is available yet.</p>}
      </section>
      <section className="panel section">
        <h2>Reports by category</h2>
        {categories.length ? <ul className="distribution">{categories.map(([category, count]) =>
          <li key={category}>
            <label>{labels[category] || category} · {count}
              <meter min={0} max={categorized} value={count} />
            </label>
          </li>)}</ul> : <p>Categories appear once documents are analyzed.</p>}
      </section>
    </div>
    <section className="panel section">
      <h2>Extracted laboratory results</h2>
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
      <h2>Recent results outside their printed ranges</h2>
      {data.findings?.length ? <ul className="row-list">{data.findings.map(row => {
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
  </>
}
