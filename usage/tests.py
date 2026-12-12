"""Unit tests for data cleaning, alert detection, and API endpoints."""

import json
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import Client, SimpleTestCase

from .data_loader import build_dashboard_payload, detect_alerts, load_and_clean_usage


class DataCleaningTests(SimpleTestCase):
    """Verify rough-edge normalization, alert thresholds, and API filtering."""

    def test_handles_duplicates_null_p95_negative_cost_and_case_collisions(self) -> None:
        """Ensure duplicates, collisions, nulls, negative costs, and sorting are handled."""
        sample = [
            {
                'date': '2026-10-12',
                'service': 'payments-api',
                'region': 'ap-south-1',
                'requests': 1000,
                'errors': 10,
                'p95_ms': 200,
                'cost_usd': 10.0,
            },
            # Exact duplicate
            {
                'date': '2026-10-12',
                'service': 'payments-api',
                'region': 'ap-south-1',
                'requests': 1000,
                'errors': 10,
                'p95_ms': 200,
                'cost_usd': 10.0,
            },
            # Case collision on same date
            {
                'date': '2026-10-12',
                'service': 'Payments-API',
                'region': 'ap-south-1',
                'requests': 500000,
                'errors': 500,
                'p95_ms': 45,
                'cost_usd': 140.0,
            },
            # Null p95_ms and negative cost_usd, out-of-order date
            {
                'date': '2026-10-09',
                'service': 'search',
                'region': 'ap-southeast-1',
                'requests': 2000,
                'errors': 40,
                'p95_ms': None,
                'cost_usd': -50.0,
            },
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / 'usage.json'
            path.write_text(json.dumps(sample), encoding='utf-8')
            rows, quality = load_and_clean_usage(path)

        self.assertEqual(quality['raw_count'], 4)
        self.assertEqual(quality['cleaned_count'], 2)
        self.assertEqual(quality['exact_duplicates_removed'], 1)
        self.assertEqual(quality['case_collisions_quarantined'], 1)
        self.assertEqual(quality['null_p95_count'], 1)
        self.assertEqual(quality['negative_cost_count'], 1)
        self.assertTrue(quality['out_of_order_fixed'])
        self.assertEqual([r['date'] for r in rows], ['2026-10-09', '2026-10-12'])
        self.assertIsNone(rows[0]['p95_ms'])
        self.assertIsNone(rows[0]['cost_usd'])

    def test_detect_alerts_flags_degrading_service(self) -> None:
        """Verify recent 7-day error and latency spikes trigger a critical alert."""
        rows = []
        for day in range(1, 21):
            is_recent = day >= 14
            rows.append({
                'date': f'2026-10-{day:02d}',
                'service': 'search',
                'region': 'ap-southeast-1',
                'requests': 100_000,
                'errors': 4_000 if is_recent else 500,
                'error_rate_pct': 4.0 if is_recent else 0.5,
                'p95_ms': 1100.0 if is_recent else 240.0,
                'cost_usd': 120.0,
            })

        alerts = detect_alerts(rows)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]['service'], 'search')
        self.assertEqual(alerts[0]['severity'], 'critical')

    def test_real_dataset_and_api_filtering(self) -> None:
        """Verify real dataset aggregation and HTTP endpoints return expected shapes."""
        payload = build_dashboard_payload(settings.DATA_FILE_PATH, service_filter='search')
        self.assertEqual(payload['summary']['active_services'], 1)
        self.assertEqual(payload['services'][0]['service'], 'search')
        self.assertGreater(payload['summary']['total_cost_usd'], 3000)

        client = Client()
        home_resp = client.get('/')
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'SafeAI Ops')
        self.assertContains(home_resp, '/static/usage/app.js')

        resp = client.get('/api/usage/?service=auth-api&from=2026-10-01&to=2026-10-05')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['summary']['active_services'], 1)
        self.assertEqual(data['summary']['days_covered'], 5)
        self.assertEqual(len(data['records']), 5)
