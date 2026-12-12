"""HTTP views for the SafeAI operations triage dashboard."""

from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render

from .data_loader import build_dashboard_payload


def index(request: HttpRequest) -> HttpResponse:
    """Render the single-page React operations dashboard."""
    return render(request, 'usage/index.html')


def usage_api(request: HttpRequest) -> JsonResponse:
    """Return cleaned, filtered service usage metrics, alerts, and quality notes.

    Query parameters:
        service: Filter to a single service name (e.g. `search`).
        from: Inclusive start date (`YYYY-MM-DD`).
        to: Inclusive end date (`YYYY-MM-DD`).
        q: Substring search across service, region, or date.
    """
    payload = build_dashboard_payload(
        data_path=settings.DATA_FILE_PATH,
        service_filter=request.GET.get('service', ''),
        date_from=request.GET.get('from', ''),
        date_to=request.GET.get('to', ''),
        search_query=request.GET.get('q', ''),
    )
    return JsonResponse(payload)
