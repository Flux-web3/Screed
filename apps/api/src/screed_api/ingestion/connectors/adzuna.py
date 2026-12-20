"""Adzuna search API connector (one source per country), disabled by policy.

Official references (reviewed 2026-12-19): https://developer.adzuna.com/overview,
https://developer.adzuna.com/docs/search and
https://developer.adzuna.com/docs/terms_of_service.

``GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`` with
``app_id``/``app_key`` returns aggregated adverts. The terms permit
commercial organisations a 14-day trial; any revenue- or lead-generating use
afterwards needs a licence agreement, and each displayed advert must carry an
"Adzuna" label hyperlinked to Adzuna. This connector is therefore registered
pending review and never runs without that agreement and owner approval.

Data handling (no guessing):

* ``salary_min``/``salary_max`` are kept only as metadata: the response does
  not state a currency or pay period, and ``salary_is_predicted`` values are
  Adzuna estimates, not employer facts.
* ``created`` is when Adzuna lists the advert, not necessarily the employer's
  publication date, so it is stored as metadata, not ``published_at``.
* Descriptions are snippets ("we currently only provide a snippet").
* The search is incremental (``max_days_old``), not a snapshot: absence from a
  run never closes a listing.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from screed_api.config import Settings
from screed_api.ingestion.approvals import authorization_for
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    amount,
    default_client_factory,
    employment_type,
    html_to_text,
    provenance,
    require_dict,
    require_list,
    single_line,
)
from screed_api.ingestion.contracts import (
    CandidateRejected,
    ConnectorDescriptor,
    ConnectorError,
    FetchContext,
    JobCandidate,
    RawListing,
    RejectionReason,
    SourceConnector,
    SourceKind,
    SourcePage,
    SourcePolicy,
)

API_HOST = "api.adzuna.com"
_CURSOR = "page:"

ADZUNA_POLICY = SourcePolicy(
    provider="Adzuna API",
    access_method="Authenticated JSON API (app_id + app_key), GET /v1/api/jobs/{country}/search/{page}",
    terms_url="https://developer.adzuna.com/docs/terms_of_service",
    attribution_required=True,
    attribution_text="Adzuna",
    attribution_url="https://www.adzuna.com",
    retention_policy=(
        "Not stated; on termination all Adzuna data must be removed from SCREED's pages."
    ),
    commercial_use=(
        "14-day trial for commercial organisations; revenue- or lead-generating use requires a "
        "licence agreement with Adzuna (not in place)."
    ),
    geographic_coverage=(
        "Country-specific endpoints; the official pages read list only 'gb'. Nigeria is not "
        "documented."
    ),
    rate_limit_notes="Per-account limits shown in the Adzuna dashboard; not published.",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#adzuna-api",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-19",
)


def source_key(country: str) -> str:
    return f"adzuna-{country}"


def descriptor_for(country: str, *, credentials: bool) -> ConnectorDescriptor:
    key = source_key(country)
    return ConnectorDescriptor(
        provider_family="adzuna",
        source_key=key,
        display_name=f"Adzuna ({country.upper()})",
        kind=SourceKind.LIVE,
        authorization_status=authorization_for(key),
        policy=ADZUNA_POLICY,
        base_url=f"https://{API_HOST}/v1/api/jobs/{country}/search",
        rate_limit_per_minute=20,
        # Redirect URLs are Adzuna tracking links, not employer job URLs.
        urls_identify_jobs=False,
        full_snapshot=False,
        min_run_interval_seconds=3600,
        credentials_configured=credentials,
    )


class AdzunaConnector(SourceConnector):
    def __init__(
        self,
        descriptor: ConnectorDescriptor,
        country: str,
        settings: Settings,
        client: ClientFactory,
    ) -> None:
        self.descriptor = descriptor
        self.country = country
        self.settings = settings
        self._client = client

    def _credentials(self) -> tuple[str, str]:
        app_id, app_key = self.settings.adzuna_app_id, self.settings.adzuna_app_key
        if app_id is None or app_key is None:
            raise ConnectorError(
                "missing_credentials",
                "ADZUNA_APP_ID and ADZUNA_APP_KEY are not set",
                retryable=False,
            )
        return app_id.get_secret_value(), app_key.get_secret_value()

    def max_days_old(self, sync_state: dict[str, Any], now: datetime) -> int:
        """Look back to the last successful run (plus a day of overlap)."""
        initial = self.settings.adzuna_initial_max_days_old
        last = sync_state.get("last_success_at")
        if not isinstance(last, str):
            return initial
        try:
            elapsed = (now - datetime.fromisoformat(last)).total_seconds()
        except (TypeError, ValueError):
            return initial
        return max(1, min(initial, math.ceil(elapsed / 86400) + 1))

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        app_id, app_key = self._credentials()
        page = _decode(cursor)
        if page > self.settings.adzuna_max_pages:
            return SourcePage(listings=[], next_cursor=None)
        per_page = min(self.settings.adzuna_results_per_page, context.max_items_per_page)
        now = datetime.now().astimezone()
        params = {
            "app_id": app_id,
            "app_key": app_key,
            "results_per_page": per_page,
            "max_days_old": self.max_days_old(context.sync_state, now),
            "sort_by": "date",
            "content-type": "application/json",
        }
        with self._client() as client:
            body = require_dict(
                client.get_json(
                    f"https://{API_HOST}/v1/api/jobs/{self.country}/search/{page}", params
                ),
                "search response",
            )
        results = require_list(body.get("results"), "results")
        listings = [
            RawListing(payload=r, external_id=_id(r.get("id")))
            if isinstance(r, dict)
            else RawListing(payload={"_invalid": repr(r)[:200]})
            for r in results
        ]
        more = len(results) >= per_page and page < self.settings.adzuna_max_pages
        return SourcePage(listings=listings, next_cursor=f"{_CURSOR}{page + 1}" if more else None)

    def normalize(self, listing: RawListing) -> JobCandidate:
        ad = listing.payload
        url = ad.get("redirect_url")
        if not isinstance(url, str):
            raise CandidateRejected(RejectionReason.INVALID_URL, "redirect_url is missing")
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        company = ad.get("company") if isinstance(ad.get("company"), dict) else {}
        location = ad.get("location") if isinstance(ad.get("location"), dict) else {}
        category = ad.get("category") if isinstance(ad.get("category"), dict) else {}
        contract_time = ad.get("contract_time")
        contract_type = ad.get("contract_type")
        etype = employment_type(contract_time) or (
            "contract" if contract_type == "contract" else None
        )
        predicted = str(ad.get("salary_is_predicted", "")) in {"1", "true", "True"}
        fields = {
            "external_id": "id",
            "title": "title",
            "original_url": "redirect_url",
            "country_code": "search country endpoint",
            "description": "description (snippet)",
        }
        company_name = single_line(company.get("display_name"), 240)
        if company_name:
            fields["company_name"] = "company.display_name"
        location_text = single_line(location.get("display_name"), 500)
        if location_text:
            fields["location_text"] = "location.display_name"
        if etype:
            fields["employment_type"] = "contract_time / contract_type"
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(ad.get("title")) or "",
            company_name=company_name,
            description=html_to_text(ad.get("description")),
            location_text=location_text,
            country_code=self.country.upper(),
            employment_type=etype,
            original_url=url,
            source_metadata={
                "provider": "adzuna",
                "country": self.country,
                "description_truncated": True,
                "adzuna_created": ad.get("created") if isinstance(ad.get("created"), str) else None,
                "location_area": [a for a in location.get("area") or [] if isinstance(a, str)][:6],
                "category": category.get("label")
                if isinstance(category.get("label"), str)
                else None,
                "contract_type": contract_type if isinstance(contract_type, str) else None,
                "contract_time": contract_time if isinstance(contract_time, str) else None,
                # Amounts without a stated currency/period, possibly predicted: metadata only.
                "salary_reported": {
                    "min": _metadata_amount(ad.get("salary_min")),
                    "max": _metadata_amount(ad.get("salary_max")),
                    "predicted": predicted,
                },
                "provenance": provenance(**fields),
            },
        )

    def next_sync_state(self, previous: dict[str, Any], completed_at: datetime) -> dict[str, Any]:
        return {**previous, "last_success_at": completed_at.isoformat()}


def _metadata_amount(value: Any) -> str | None:
    try:
        number = amount(value, field_name="salary")
    except CandidateRejected:
        return None
    return format(number, "f") if number is not None else None


def _id(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    return text[:300] or None


def _decode(cursor: str | None) -> int:
    if cursor is None:
        return 1
    if not cursor.startswith(_CURSOR) or not cursor[len(_CURSOR) :].isdigit():
        raise ConnectorError("invalid_cursor", "unrecognised Adzuna cursor", retryable=False)
    return int(cursor[len(_CURSOR) :])


def adzuna_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]]:
    client = default_client_factory(settings, frozenset({API_HOST}), transport=transport)
    credentials = settings.adzuna_app_id is not None and settings.adzuna_app_key is not None
    result: list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]] = []
    for country in settings.adzuna_countries:
        if len(country) != 2:
            raise ValueError(f"Adzuna country must be a two-letter code, got {country!r}")
        descriptor = descriptor_for(country, credentials=credentials)
        result.append(
            (descriptor, lambda d=descriptor, c=country: AdzunaConnector(d, c, settings, client))
        )
    return result
