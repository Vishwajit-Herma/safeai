"""Data ingestion, cleaning, aggregation, and alert detection for service usage.

This module turns raw, imperfect daily usage JSON into a normalized dataset
suitable for an operations lead's morning triage. Rough edges (duplicates,
case-variant key collisions, null latencies, negative costs, and unsorted rows)
are handled explicitly and recorded in a structured quality report.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_RECENT_WINDOW_DAYS = 7
_LATENCY_SPIKE_PCT = 50.0
_CHRONIC_LATENCY_MS = 800.0
_ERROR_RATE_MULTIPLIER = 2.0
_MIN_ALERT_ERROR_RATE_PCT = 1.0


def _safe_rate(errors: int, requests: int) -> float:
    """Return error rate percentage rounded to 3 decimals, or 0.0 when empty."""
    if requests <= 0:
        return 0.0
    return round((errors / requests) * 100.0, 3)


def _safe_cost_per_million(cost: float, requests: int) -> float:
    """Return spend per 1M requests in USD, or 0.0 when request volume is zero."""
    if requests <= 0:
        return 0.0
    return round((cost / requests) * 1_000_000.0, 2)


def _normalize_record(
    row: dict[str, Any],
    quality: dict[str, Any],
) -> tuple[dict[str, Any], str, tuple[Any, ...]]:
    """Normalize a single raw usage entry and record any field-level anomalies.

    Args:
        row: Raw JSON dictionary representing one service-day observation.
        quality: Mutable quality report dictionary updated in place.

    Returns:
        A tuple of `(normalized_record, raw_service_name, exact_dedupe_signature)`.
    """
    date = str(row.get('date', '')).strip()
    raw_service = str(row.get('service', '')).strip()
    service = raw_service.lower()
    region = str(row.get('region', '')).strip()
    requests = max(0, int(row.get('requests') or 0))
    errors = max(0, int(row.get('errors') or 0))
    p95_raw = row.get('p95_ms')
    cost_raw = row.get('cost_usd')

    # Keep missing latency as None instead of 0 so averages are not artificially lowered.
    p95_ms: float | None = float(p95_raw) if p95_raw is not None else None
    if p95_ms is None:
        quality['null_p95_count'] += 1
        quality['notes'].append(
            f'Excluded null p95_ms for {service} on {date} from latency averages.'
        )

    # Negative cost entries (e.g. billing credits/corrupt rows) are excluded from spend totals.
    cost_usd: float | None
    if cost_raw is None or float(cost_raw) < 0:
        quality['negative_cost_count'] += 1
        quality['notes'].append(
            f'Excluded invalid negative cost ({cost_raw}) for {service} on {date} from spend totals.'
        )
        cost_usd = None
    else:
        cost_usd = round(float(cost_raw), 2)

    record = {
        'date': date,
        'service': service,
        'region': region,
        'requests': requests,
        'errors': errors,
        'error_rate_pct': _safe_rate(errors, requests),
        'p95_ms': p95_ms,
        'cost_usd': cost_usd,
    }
    exact_sig = (date, service, region, requests, errors, p95_raw, cost_raw)
    return record, raw_service, exact_sig


def load_and_clean_usage(data_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load raw usage JSON, clean rough edges, and return sorted records + audit report.

    Args:
        data_path: Path to the raw `service-usage.json` file.

    Returns:
        A tuple of `(cleaned_rows, quality_report)`.
    """
    with data_path.open('r', encoding='utf-8') as f:
        raw_rows: list[dict[str, Any]] = json.load(f)

    quality: dict[str, Any] = {
        'raw_count': len(raw_rows),
        'exact_duplicates_removed': 0,
        'case_collisions_quarantined': 0,
        'null_p95_count': 0,
        'negative_cost_count': 0,
        'out_of_order_fixed': False,
        'notes': [],
    }

    seen_exact: set[tuple[Any, ...]] = set()
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    cleaned_rows: list[dict[str, Any]] = []
    prev_date = ''

    for row in raw_rows:
        date = str(row.get('date', '')).strip()
        if prev_date and date < prev_date:
            quality['out_of_order_fixed'] = True
        prev_date = date

        record, raw_service, exact_sig = _normalize_record(row, quality)
        service = record['service']

        if exact_sig in seen_exact:
            quality['exact_duplicates_removed'] += 1
            quality['notes'].append(
                f'Removed exact duplicate row for {service} on {date}.'
            )
            continue
        seen_exact.add(exact_sig)

        key = (date, service)
        if key in by_key:
            # Quarantine case-variant collisions (e.g., 2026-10-19 'Payments-API' alongside
            # 'payments-api') rather than silently summing mismatched traffic into one service.
            quality['case_collisions_quarantined'] += 1
            quality['notes'].append(
                f'Quarantined conflicting {raw_service!r} row on {date} '
                f'({record["requests"]:,} reqs, {record["p95_ms"]} ms p95) '
                f'to avoid corrupting {service} totals.'
            )
            continue

        by_key[key] = record
        cleaned_rows.append(record)

    cleaned_rows.sort(key=lambda r: (r['date'], r['service']))
    quality['cleaned_count'] = len(cleaned_rows)
    return cleaned_rows, quality


def _summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute weighted error rate, average p95 latency, and spend efficiency for rows."""
    total_requests = sum(r['requests'] for r in rows)
    total_errors = sum(r['errors'] for r in rows)
    p95_values = [r['p95_ms'] for r in rows if r['p95_ms'] is not None]
    cost_values = [r['cost_usd'] for r in rows if r['cost_usd'] is not None]

    total_cost = round(sum(cost_values), 2)
    avg_p95 = round(sum(p95_values) / len(p95_values), 1) if p95_values else None
    dates = sorted({r['date'] for r in rows})

    return {
        'total_requests': total_requests,
        'total_errors': total_errors,
        'error_rate_pct': _safe_rate(total_errors, total_requests),
        'avg_p95_ms': avg_p95,
        'total_cost_usd': total_cost,
        'cost_per_million_req': _safe_cost_per_million(total_cost, total_requests),
        'active_services': len({r['service'] for r in rows}),
        'days_covered': len(dates),
        'date_range': {'from': dates[0], 'to': dates[-1]} if dates else None,
    }


def _evaluate_service_alert(
    service: str,
    recent: list[dict[str, Any]],
    baseline: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Compare a service's recent window against its baseline and return an alert if degraded."""
    if not recent or not baseline:
        return None

    rec_err_rate = _safe_rate(
        sum(r['errors'] for r in recent),
        sum(r['requests'] for r in recent),
    )
    base_err_rate = _safe_rate(
        sum(r['errors'] for r in baseline),
        sum(r['requests'] for r in baseline),
    )

    rec_p95_vals = [r['p95_ms'] for r in recent if r['p95_ms'] is not None]
    base_p95_vals = [r['p95_ms'] for r in baseline if r['p95_ms'] is not None]
    rec_p95 = sum(rec_p95_vals) / len(rec_p95_vals) if rec_p95_vals else None
    base_p95 = sum(base_p95_vals) / len(base_p95_vals) if base_p95_vals else None

    reasons: list[str] = []
    severity = 'info'

    if (
        base_err_rate > 0
        and rec_err_rate >= base_err_rate * _ERROR_RATE_MULTIPLIER
        and rec_err_rate >= _MIN_ALERT_ERROR_RATE_PCT
    ):
        reasons.append(
            f'Error rate jumped from {base_err_rate:.2f}% to {rec_err_rate:.2f}% in the last 7 days'
        )
        severity = 'critical'

    if rec_p95 is not None and base_p95 is not None and base_p95 > 0:
        pct_change = ((rec_p95 - base_p95) / base_p95) * 100.0
        if pct_change >= _LATENCY_SPIKE_PCT:
            reasons.append(
                f'p95 latency climbed +{pct_change:.0f}% ({base_p95:.0f} ms -> {rec_p95:.0f} ms)'
            )
            severity = 'critical'

    if not reasons and rec_p95 is not None and rec_p95 >= _CHRONIC_LATENCY_MS:
        reasons.append(
            f'Chronically high p95 latency ({rec_p95:.0f} ms avg in last 7 days)'
        )
        severity = 'warning'

    if not reasons:
        return None

    return {
        'id': f'alert-{service}',
        'service': service,
        'severity': severity,
        'title': f'{service} requires attention',
        'details': ' • '.join(reasons),
        'recent_error_rate_pct': rec_err_rate,
        'recent_avg_p95_ms': round(rec_p95, 1) if rec_p95 is not None else None,
    }


def detect_alerts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Identify services degrading in the most recent 7 days vs. prior baseline.

    Args:
        rows: Cleaned, date-scoped usage records.

    Returns:
        List of alert dictionaries sorted by severity (`critical` first) and service name.
    """
    if not rows:
        return []

    all_dates = sorted({r['date'] for r in rows})
    if len(all_dates) <= _RECENT_WINDOW_DAYS:
        return []

    latest_date = datetime.strptime(all_dates[-1], '%Y-%m-%d').date()
    cutoff_str = (latest_date - timedelta(days=_RECENT_WINDOW_DAYS - 1)).strftime('%Y-%m-%d')

    by_service: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_service[row['service']].append(row)

    alerts: list[dict[str, Any]] = []
    for service, s_rows in sorted(by_service.items()):
        recent = [r for r in s_rows if r['date'] >= cutoff_str]
        baseline = [r for r in s_rows if r['date'] < cutoff_str]
        alert = _evaluate_service_alert(service, recent, baseline)
        if alert is not None:
            alerts.append(alert)

    severity_order = {'critical': 0, 'warning': 1, 'info': 2}
    alerts.sort(key=lambda a: (severity_order.get(a['severity'], 9), a['service']))
    return alerts


def _build_service_rollups(
    by_service: dict[str, list[dict[str, Any]]],
    alerts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build per-service summary rows with sparkline series, ordered by error rate."""
    alert_map = {a['service']: a for a in alerts}
    rollups: list[dict[str, Any]] = []

    for svc, s_rows in sorted(by_service.items()):
        s_summary = _summarize_rows(s_rows)
        s_alert = alert_map.get(svc)
        rollups.append({
            'service': svc,
            'region': s_rows[0]['region'],
            'requests': s_summary['total_requests'],
            'errors': s_summary['total_errors'],
            'error_rate_pct': s_summary['error_rate_pct'],
            'avg_p95_ms': s_summary['avg_p95_ms'],
            'total_cost_usd': s_summary['total_cost_usd'],
            'cost_per_million_req': s_summary['cost_per_million_req'],
            'status': s_alert['severity'] if s_alert else 'healthy',
            'daily_error_rates': [
                {'date': r['date'], 'value': r['error_rate_pct']} for r in s_rows
            ],
            'daily_p95': [
                {'date': r['date'], 'value': r['p95_ms']} for r in s_rows
            ],
        })

    rollups.sort(key=lambda s: (-s['error_rate_pct'], -s['requests']))
    return rollups


def _build_daily_series(
    by_date: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Build chronologically ordered daily aggregate metrics."""
    series: list[dict[str, Any]] = []
    for dt in sorted(by_date.keys()):
        d_summary = _summarize_rows(by_date[dt])
        series.append({
            'date': dt,
            'requests': d_summary['total_requests'],
            'errors': d_summary['total_errors'],
            'error_rate_pct': d_summary['error_rate_pct'],
            'avg_p95_ms': d_summary['avg_p95_ms'],
            'total_cost_usd': d_summary['total_cost_usd'],
        })
    return series


def build_dashboard_payload(
    data_path: Path,
    service_filter: str = '',
    date_from: str = '',
    date_to: str = '',
    search_query: str = '',
) -> dict[str, Any]:
    """Filter cleaned records and assemble the full API response payload.

    Args:
        data_path: Path to the raw JSON dataset.
        service_filter: Optional canonical service name (or `'all'`).
        date_from: Optional inclusive start date (`YYYY-MM-DD`).
        date_to: Optional inclusive end date (`YYYY-MM-DD`).
        search_query: Optional case-insensitive substring matching service, region, or date.

    Returns:
        Dictionary containing summary KPIs, alerts, data-quality audit, service rollups,
        daily series, filtered records, and available filter options.
    """
    all_rows, quality = load_and_clean_usage(data_path)
    available_services = sorted({r['service'] for r in all_rows})
    all_dates = sorted({r['date'] for r in all_rows})

    # Evaluate alerts across all services within the selected date range so critical
    # degradation remains visible even when the user narrows the service filter.
    date_scoped = [
        r for r in all_rows
        if (not date_from or r['date'] >= date_from)
        and (not date_to or r['date'] <= date_to)
    ]
    alerts = detect_alerts(date_scoped)

    service_norm = service_filter.strip().lower()
    q_norm = search_query.strip().lower()

    filtered = [
        r for r in date_scoped
        if (not service_norm or service_norm == 'all' or r['service'] == service_norm)
        and (
            not q_norm
            or q_norm in r['service']
            or q_norm in r['region'].lower()
            or q_norm in r['date']
        )
    ]

    by_service: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in filtered:
        by_service[row['service']].append(row)
        by_date[row['date']].append(row)

    return {
        'summary': _summarize_rows(filtered),
        'alerts': alerts,
        'data_quality': quality,
        'services': _build_service_rollups(by_service, alerts),
        'daily': _build_daily_series(by_date),
        'records': filtered,
        'available_services': available_services,
        'available_dates': {
            'min': all_dates[0] if all_dates else '',
            'max': all_dates[-1] if all_dates else '',
        },
    }
