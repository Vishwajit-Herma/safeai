const { useState, useEffect, useMemo } = React;
const html = htm.bind(React.createElement);

function formatNum(n) {
  if (n === null || n === undefined) return '—';
  return Number(n).toLocaleString();
}

function formatMoney(n) {
  if (n === null || n === undefined) return 'Excluded';
  return `$${Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function Sparkline({ points, color = '#60a5fa' }) {
  const valid = points.filter((p) => p.value !== null && p.value !== undefined);
  if (valid.length < 2) return html`<span style=${{ color: '#9aa7c7' }}>—</span>`;

  const w = 110;
  const h = 28;
  const pad = 3;
  const vals = valid.map((p) => p.value);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;

  const coords = valid.map((p, idx) => {
    const x = pad + (idx / (valid.length - 1)) * (w - pad * 2);
    const y = h - pad - ((p.value - min) / span) * (h - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  return html`
    <svg width=${w} height=${h} viewBox=${`0 0 ${w} ${h}`} aria-label="trend sparkline">
      <polyline
        fill="none"
        stroke=${color}
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        points=${coords.join(' ')}
      />
    </svg>
  `;
}

function DailyTrendChart({ daily, metric }) {
  if (!daily || daily.length === 0) {
    return html`<p className="subtitle">No data points in current filter.</p>`;
  }

  const w = 880;
  const h = 210;
  const padL = 52;
  const padR = 16;
  const padT = 16;
  const padB = 34;

  const getValue = (d) => {
    if (metric === 'p95') return d.avg_p95_ms;
    if (metric === 'cost') return d.total_cost_usd;
    return d.error_rate_pct;
  };

  const validVals = daily.map(getValue).filter((v) => v !== null && v !== undefined);
  const maxVal = Math.max(...validVals, 0.01);
  const barW = Math.max(8, (w - padL - padR) / daily.length - 4);

  const color = metric === 'p95' ? '#f59e0b' : metric === 'cost' ? '#10b981' : '#ef4444';
  const unit = metric === 'p95' ? ' ms' : metric === 'cost' ? '$' : '%';

  return html`
    <div className="chart-box">
      <svg viewBox=${`0 0 ${w} ${h}`} style=${{ width: '100%', minWidth: '580px', height: 'auto' }}>
        <line x1=${padL} y1=${h - padB} x2=${w - padR} y2=${h - padB} stroke="#263257" />
        <text x=${padL - 8} y=${padT + 8} fill="#9aa7c7" font-size="11" text-anchor="end">
          ${metric === 'cost' ? `$${maxVal.toFixed(0)}` : `${maxVal.toFixed(metric === 'p95' ? 0 : 2)}${unit}`}
        </text>
        <text x=${padL - 8} y=${h - padB} fill="#9aa7c7" font-size="11" text-anchor="end">0</text>
        ${daily.map((d, idx) => {
          const val = getValue(d) ?? 0;
          const barH = (val / maxVal) * (h - padT - padB);
          const x = padL + idx * ((w - padL - padR) / daily.length) + 2;
          const y = h - padB - barH;
          const showLabel = idx === 0 || idx === daily.length - 1 || idx % 5 === 0;
          return html`
            <g key=${d.date}>
              <rect x=${x} y=${y} width=${barW} height=${Math.max(1, barH)} rx="2" fill=${color} opacity="0.85">
                <title>${`${d.date}: ${metric === 'cost' ? `$${val.toFixed(2)}` : `${val}${unit}`}`}</title>
              </rect>
              ${showLabel && html`
                <text x=${x + barW / 2} y=${h - 12} fill="#9aa7c7" font-size="10" text-anchor="middle">
                  ${d.date.slice(5)}
                </text>
              `}
            </g>
          `;
        })}
      </svg>
    </div>
  `;
}

function App() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [service, setService] = useState('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [search, setSearch] = useState('');
  const [chartMetric, setChartMetric] = useState('error_rate');
  const [showQualityNotes, setShowQualityNotes] = useState(false);

  // frty2-inspired morning triage state persisted locally
  const [ackedIds, setAckedIds] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem('safeai_acked_alerts') || '[]');
    } catch {
      return [];
    }
  });

  useEffect(() => {
    const params = new URLSearchParams();
    if (service && service !== 'all') params.set('service', service);
    if (dateFrom) params.set('from', dateFrom);
    if (dateTo) params.set('to', dateTo);
    if (search.trim()) params.set('q', search.trim());

    setLoading(true);
    fetch(`/api/usage/?${params.toString()}`)
      .then((res) => {
        if (!res.ok) throw new Error(`API error (${res.status})`);
        return res.json();
      })
      .then((payload) => {
        setData(payload);
        setError('');
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [service, dateFrom, dateTo, search]);

  const toggleAck = (id) => {
    setAckedIds((prev) => {
      const next = prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id];
      localStorage.setItem('safeai_acked_alerts', JSON.stringify(next));
      return next;
    });
  };

  const resetFilters = () => {
    setService('all');
    setDateFrom('');
    setDateTo('');
    setSearch('');
  };

  const summary = data?.summary;
  const quality = data?.data_quality;

  const qualityIssueCount = useMemo(() => {
    if (!quality) return 0;
    return (
      quality.exact_duplicates_removed +
      quality.case_collisions_quarantined +
      quality.null_p95_count +
      quality.negative_cost_count
    );
  }, [quality]);

  if (error) {
    return html`<div className="container"><div className="panel">Error loading dashboard: ${error}</div></div>`;
  }

  return html`
    <div className="container">
      <div className="header">
        <div>
          <h1>Morning Operations Triage</h1>
          <p className="subtitle">
            30-day service reliability, latency & spend overview for quick morning decisions
          </p>
        </div>
        ${summary?.date_range && html`
          <span className="badge">
            Window: ${summary.date_range.from} to ${summary.date_range.to} (${summary.days_covered}d)
          </span>
        `}
      </div>

      <div className="filters">
        <div className="field">
          <label>Service</label>
          <select value=${service} onChange=${(e) => setService(e.target.value)}>
            <option value="all">All Services (${data?.available_services?.length || 8})</option>
            ${(data?.available_services || []).map((svc) => html`
              <option key=${svc} value=${svc}>${svc}</option>
            `)}
          </select>
        </div>
        <div className="field">
          <label>From Date</label>
          <input
            type="date"
            value=${dateFrom}
            min=${data?.available_dates?.min || ''}
            max=${data?.available_dates?.max || ''}
            onChange=${(e) => setDateFrom(e.target.value)}
          />
        </div>
        <div className="field">
          <label>To Date</label>
          <input
            type="date"
            value=${dateTo}
            min=${data?.available_dates?.min || ''}
            max=${data?.available_dates?.max || ''}
            onChange=${(e) => setDateTo(e.target.value)}
          />
        </div>
        <div className="field">
          <label>Search (service / region / date)</label>
          <input
            type="text"
            placeholder="e.g. search, eu-west-1, 10-27"
            value=${search}
            onChange=${(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="filter-actions">
          <button className="btn" onClick=${resetFilters}>Reset Filters</button>
        </div>
      </div>

      ${data?.alerts?.length > 0 && html`
        <div className="alerts-section">
          ${data.alerts.map((a) => {
            const isAcked = ackedIds.includes(a.id);
            return html`
              <div key=${a.id} className=${`alert-card ${a.severity} ${isAcked ? 'acked' : ''}`}>
                <div>
                  <div className="alert-title">
                    <span className=${`badge ${a.severity}`} style=${{ marginRight: '8px' }}>
                      ${a.severity.toUpperCase()}
                    </span>
                    ${a.title}
                    ${isAcked && html`<span style=${{ color: '#6ee7b7', marginLeft: '8px', fontSize: '0.8rem' }}>✓ Acknowledged</span>`}
                  </div>
                  <div className="alert-details">${a.details}</div>
                </div>
                <div className="alert-actions">
                  <button className="btn sm primary" onClick=${() => setService(a.service)}>
                    Inspect ${a.service}
                  </button>
                  <button className="btn sm" onClick=${() => toggleAck(a.id)}>
                    ${isAcked ? 'Reopen' : 'Acknowledge'}
                  </button>
                </div>
              </div>
            `;
          })}
        </div>
      `}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Weighted Error Rate</div>
          <div className="kpi-value">${loading ? '...' : `${summary?.error_rate_pct ?? 0}%`}</div>
          <div className="kpi-sub">
            ${formatNum(summary?.total_errors)} errors across ${formatNum(summary?.total_requests)} requests
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Average p95 Latency</div>
          <div className="kpi-value">${loading ? '...' : `${summary?.avg_p95_ms ?? '—'} ms`}</div>
          <div className="kpi-sub">
            Across ${summary?.active_services ?? 0} active service(s) (null samples excluded)
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Total Spend & Efficiency</div>
          <div className="kpi-value">${loading ? '...' : formatMoney(summary?.total_cost_usd)}</div>
          <div className="kpi-sub">
            ${formatMoney(summary?.cost_per_million_req)} per 1M requests
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2>Service Health Breakdown</h2>
          <span className="subtitle">Click any row to filter dashboard to that service</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Service</th>
                <th>Region</th>
                <th className="num">Requests</th>
                <th className="num">Errors</th>
                <th className="num">Error Rate</th>
                <th className="num">Avg p95</th>
                <th className="num">Spend</th>
                <th className="num">$/1M Reqs</th>
                <th>Error Trend</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              ${(data?.services || []).map((s) => html`
                <tr
                  key=${s.service}
                  className=${`clickable ${service === s.service ? 'selected' : ''}`}
                  onClick=${() => setService(service === s.service ? 'all' : s.service)}
                >
                  <td><strong>${s.service}</strong></td>
                  <td>${s.region}</td>
                  <td className="num">${formatNum(s.requests)}</td>
                  <td className="num">${formatNum(s.errors)}</td>
                  <td className="num">${s.error_rate_pct.toFixed(2)}%</td>
                  <td className="num">${s.avg_p95_ms !== null ? `${s.avg_p95_ms} ms` : '—'}</td>
                  <td className="num">${formatMoney(s.total_cost_usd)}</td>
                  <td className="num">${formatMoney(s.cost_per_million_req)}</td>
                  <td>
                    <${Sparkline}
                      points=${s.daily_error_rates}
                      color=${s.status === 'critical' ? '#ef4444' : s.status === 'warning' ? '#f59e0b' : '#60a5fa'}
                    />
                  </td>
                  <td><span className=${`badge ${s.status}`}>${s.status}</span></td>
                </tr>
              `)}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2>Daily Trend (${service === 'all' ? 'All Services' : service})</h2>
          <div className="tabs">
            <button
              className=${`btn sm ${chartMetric === 'error_rate' ? 'primary' : ''}`}
              onClick=${() => setChartMetric('error_rate')}
            >
              Error Rate (%)
            </button>
            <button
              className=${`btn sm ${chartMetric === 'p95' ? 'primary' : ''}`}
              onClick=${() => setChartMetric('p95')}
            >
              Avg p95 (ms)
            </button>
            <button
              className=${`btn sm ${chartMetric === 'cost' ? 'primary' : ''}`}
              onClick=${() => setChartMetric('cost')}
            >
              Daily Spend ($)
            </button>
          </div>
        </div>
        <${DailyTrendChart} daily=${data?.daily || []} metric=${chartMetric} />
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2>Data Quality & Cleaning Audit</h2>
          <button className="btn sm" onClick=${() => setShowQualityNotes((v) => !v)}>
            ${showQualityNotes ? 'Hide Details' : `Show ${quality?.notes?.length || 0} Notes`}
          </button>
        </div>
        <p className="subtitle" style=${{ marginTop: 0 }}>
          Loaded ${quality?.raw_count ?? 0} raw rows → ${quality?.cleaned_count ?? 0} clean records
          (${qualityIssueCount} rough edges handled: ${quality?.exact_duplicates_removed ?? 0} duplicate,
          ${quality?.case_collisions_quarantined ?? 0} case collision,
          ${quality?.null_p95_count ?? 0} null p95,
          ${quality?.negative_cost_count ?? 0} negative cost, chronological sort applied).
        </p>
        ${showQualityNotes && html`
          <ul className="quality-list">
            ${(quality?.notes || []).map((note, i) => html`<li key=${i}>${note}</li>`)}
          </ul>
        `}
      </div>
    </div>
  `;
}

ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} />`);
