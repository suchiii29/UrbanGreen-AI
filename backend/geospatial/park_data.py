import json
import logging
import os
import random
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

import geopandas as gpd
import osmnx as ox
import requests
from dotenv import load_dotenv
from osmnx import _http, _overpass


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

logger = logging.getLogger("urbangreen.overpass")

GREEN_SPACE_CACHE_TTL_SECONDS = 24 * 60 * 60
MAX_GREEN_SPACE_CACHE_ENTRIES = 128
MAX_OVERPASS_ENDPOINTS = 3
MAX_ATTEMPTS_PER_ENDPOINT = 2
MAX_RETRY_AFTER_SECONDS = 30
MIN_ENDPOINT_INTERVAL_SECONDS = 1
REQUEST_TIMEOUT_SECONDS = min(float(ox.settings.requests_timeout), 15)
MAX_ACCESSIBILITY_REQUEST_SECONDS = 45
MAX_OVERPASS_RESPONSE_BYTES = 32 * 1024 * 1024
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
JSON_CONTENT_TYPES = {"application/json", "application/geo+json"}
UNAVAILABLE_MESSAGE = (
    "OpenStreetMap's Overpass service is temporarily unavailable. "
    "Please retry accessibility analysis."
)
DEFAULT_ALTERNATE_ENDPOINT = "https://overpass.private.coffee/api"

_GREEN_SPACE_TAGS = {
    "leisure": ["park", "garden", "nature_reserve"],
    "landuse": ["recreation_ground"],
    "natural": ["wood"],
}
_GREEN_SPACE_CACHE = OrderedDict()
_GREEN_SPACE_CACHE_LOCK = threading.RLock()
_AREA_LOCKS = {}
_AREA_LOCKS_LOCK = threading.Lock()
_OVERPASS_POLICY_LOCK = threading.RLock()
_HTTP_REQUEST_LOCK = threading.Lock()
_LAST_REQUEST_AT = {}
_OVERPASS_REQUEST_CONTEXT = threading.local()


class OverpassUnavailableError(RuntimeError):
    """Raised when Overpass endpoints cannot provide a usable response."""


class OverpassRequestError(RuntimeError):
    """Raised when Overpass rejects a request for a non-transient reason."""


class OverpassResponseError(RuntimeError):
    """Raised when an Overpass response is malformed or unsafe to parse."""


def _log_event(event, **attributes):
    logger.info(
        "%s",
        json.dumps({"event": event, **attributes}, sort_keys=True),
    )


def _study_area_key(latitude, longitude, distance):
    return (
        round(float(latitude), 6),
        round(float(longitude), 6),
        round(float(distance), 1),
    )


@contextmanager
def overpass_area_lock(latitude, longitude, distance):
    """Coalesce Overpass work for concurrent requests to the same area."""
    key = _study_area_key(latitude, longitude, distance)
    with _AREA_LOCKS_LOCK:
        entry = _AREA_LOCKS.get(key)
        if entry is None:
            entry = {"lock": threading.RLock(), "users": 0}
            _AREA_LOCKS[key] = entry
        entry["users"] += 1

    try:
        with entry["lock"]:
            yield
    finally:
        with _AREA_LOCKS_LOCK:
            entry["users"] -= 1
            if entry["users"] == 0:
                _AREA_LOCKS.pop(key, None)


def _normalize_endpoint(endpoint):
    endpoint = endpoint.strip().rstrip("/")
    if endpoint.endswith("/interpreter"):
        endpoint = endpoint[: -len("/interpreter")].rstrip("/")

    parsed = urlsplit(endpoint)
    is_local_http = (
        parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    )
    if (
        not parsed.netloc
        or (parsed.scheme != "https" and not is_local_http)
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Overpass endpoints must be HTTPS URLs without credentials, "
            "query strings, or fragments."
        )

    return endpoint


def get_overpass_endpoints():
    """Return configured Overpass API base URLs in failover order."""
    configured = os.environ.get("URBANGREEN_OVERPASS_ENDPOINTS")
    if configured is None:
        candidates = [
            ox.settings.overpass_url,
            DEFAULT_ALTERNATE_ENDPOINT,
        ]
    else:
        candidates = configured.split(",")

    endpoints = []
    for candidate in candidates:
        candidate = candidate.strip()
        if not candidate:
            continue
        normalized = _normalize_endpoint(candidate)
        if normalized not in endpoints:
            endpoints.append(normalized)

    if not endpoints:
        raise ValueError(
            "URBANGREEN_OVERPASS_ENDPOINTS must contain at least one endpoint."
        )
    if len(endpoints) > MAX_OVERPASS_ENDPOINTS:
        raise ValueError(
            f"Configure no more than {MAX_OVERPASS_ENDPOINTS} Overpass endpoints."
        )
    return tuple(endpoints)


def _endpoint_host(endpoint):
    return urlsplit(endpoint).hostname or "unknown"


def _interpreter_url(endpoint):
    return f"{endpoint.rstrip('/')}/interpreter"


def _prepared_cache_url(endpoint, data):
    request = requests.Request(
        "GET",
        _interpreter_url(endpoint),
        params=data,
    ).prepare()
    return str(request.url)


def _is_valid_overpass_payload(payload):
    return (
        isinstance(payload, dict)
        and "remark" not in payload
        and isinstance(payload.get("elements"), list)
        and all(isinstance(element, dict) for element in payload["elements"])
    )


@contextmanager
def overpass_request_budget():
    """Bound all Overpass requests made during one accessibility operation."""
    previous_deadline = getattr(
        _OVERPASS_REQUEST_CONTEXT,
        "deadline",
        None,
    )
    deadline = previous_deadline or (
        time.monotonic() + MAX_ACCESSIBILITY_REQUEST_SECONDS
    )
    _OVERPASS_REQUEST_CONTEXT.deadline = deadline
    try:
        yield deadline
    finally:
        if previous_deadline is None:
            del _OVERPASS_REQUEST_CONTEXT.deadline
        else:
            _OVERPASS_REQUEST_CONTEXT.deadline = previous_deadline


@contextmanager
def capture_overpass_request_metadata():
    """Collect cache provenance for Overpass requests in this thread."""
    previous_records = getattr(
        _OVERPASS_REQUEST_CONTEXT,
        "records",
        None,
    )
    records = []
    _OVERPASS_REQUEST_CONTEXT.records = records
    try:
        yield records
    finally:
        if previous_records is None:
            del _OVERPASS_REQUEST_CONTEXT.records
        else:
            _OVERPASS_REQUEST_CONTEXT.records = previous_records


def _record_request_metadata(
    cache_hit,
    provider,
    data_timestamp,
    retrieved_at,
):
    records = getattr(_OVERPASS_REQUEST_CONTEXT, "records", None)
    if records is not None:
        records.append(
            {
                "cache_hit": cache_hit,
                "provider": provider,
                "data_timestamp": data_timestamp,
                "retrieved_at": retrieved_at,
            }
        )


def _osm_data_timestamp(payload):
    osm3s_metadata = payload.get("osm3s")
    if not isinstance(osm3s_metadata, dict):
        return None

    timestamp = osm3s_metadata.get("timestamp_osm_base")
    if not isinstance(timestamp, str) or not timestamp.strip():
        return None
    return timestamp


def _cache_entry_timestamp(url):
    try:
        cache_path = _http._resolve_cache_filepath(url)
        modified_at = cache_path.stat().st_mtime
    except (OSError, AttributeError):
        return None

    return datetime.fromtimestamp(
        modified_at,
        timezone.utc,
    ).isoformat(timespec="seconds")


def _summarize_request_metadata(records):
    if not records:
        return {
            "provider": "OpenStreetMap Overpass",
            "cache_state": "unknown",
            "data_timestamp": None,
            "retrieved_at": None,
            "cached_at": None,
        }

    cache_hits = [record["cache_hit"] for record in records]
    if all(cache_hits):
        cache_state = "http_cache"
    elif any(cache_hits):
        cache_state = "mixed"
    else:
        cache_state = "live"

    timestamps = [
        record["data_timestamp"]
        for record in records
        if record["data_timestamp"] is not None
    ]
    retrieval_times = [
        record["retrieved_at"]
        for record in records
        if record["retrieved_at"] is not None
    ]
    providers = sorted({record["provider"] for record in records})
    return {
        "provider": ", ".join(providers),
        "cache_state": cache_state,
        "data_timestamp": max(timestamps) if timestamps else None,
        "retrieved_at": max(retrieval_times) if retrieval_times else None,
        "cached_at": None,
    }


def _find_cached_response(endpoints, data):
    if not ox.settings.use_cache:
        return None

    for endpoint in endpoints:
        cache_url = _prepared_cache_url(endpoint, data)
        try:
            cached = _http._retrieve_from_cache(cache_url)
        except (OSError, ValueError):
            cached = None
        if _is_valid_overpass_payload(cached):
            _record_request_metadata(
                cache_hit=True,
                provider="OSMnx HTTP cache",
                data_timestamp=_osm_data_timestamp(cached),
                retrieved_at=_cache_entry_timestamp(cache_url),
            )
            _log_event(
                "overpass_http_cache",
                cache_hit=True,
                endpoint_host=_endpoint_host(endpoint),
            )
            return cached
    return None


def _retry_after_seconds(value):
    if not value:
        return None

    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        pass

    try:
        retry_at = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None

    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=timezone.utc)
    return max(
        0.0,
        (retry_at - datetime.now(timezone.utc)).total_seconds(),
    )


def _wait_for_endpoint_slot(endpoint, deadline=None):
    now = time.monotonic()
    last_request = _LAST_REQUEST_AT.get(endpoint)
    if last_request is not None:
        delay = MIN_ENDPOINT_INTERVAL_SECONDS - (now - last_request)
        if delay > 0:
            if deadline is not None:
                delay = min(delay, max(0.0, deadline - now))
            time.sleep(delay)
    _LAST_REQUEST_AT[endpoint] = time.monotonic()


def _retry_delay(attempt, retry_after=None):
    exponential_delay = min(4.0, 1.0 * (2**attempt))
    jittered_delay = random.uniform(
        exponential_delay * 0.75,
        exponential_delay * 1.25,
    )
    if retry_after is not None:
        return max(jittered_delay, retry_after)
    return jittered_delay


def _decode_overpass_response(response, deadline):
    content_type = response.headers.get("Content-Type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type not in JSON_CONTENT_TYPES:
        raise OverpassResponseError("invalid_content_type")

    content_length = response.headers.get("Content-Length")
    if content_length is not None:
        try:
            declared_size = int(content_length)
        except (TypeError, ValueError):
            raise OverpassResponseError("invalid_content_length") from None
        if declared_size < 0 or declared_size > MAX_OVERPASS_RESPONSE_BYTES:
            raise OverpassResponseError("response_too_large")

    body = bytearray()
    for chunk in response.iter_content(chunk_size=64 * 1024):
        if time.monotonic() >= deadline:
            raise requests.Timeout("Overpass request budget exhausted.")
        if not chunk:
            continue
        body.extend(chunk)
        if len(body) > MAX_OVERPASS_RESPONSE_BYTES:
            raise OverpassResponseError("response_too_large")

    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, ValueError):
        raise OverpassResponseError("invalid_json") from None

    if not _is_valid_overpass_payload(payload):
        raise OverpassResponseError("invalid_response_structure")
    return payload


def _request_with_failover_until(data, deadline):
    endpoints = get_overpass_endpoints()
    cached = _find_cached_response(endpoints, data)
    if cached is not None:
        return cached

    budget_exhausted = False
    for endpoint in endpoints:
        url = _interpreter_url(endpoint)
        prepared_url = _prepared_cache_url(endpoint, data)

        for attempt in range(MAX_ATTEMPTS_PER_ENDPOINT):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                budget_exhausted = True
                break

            status_code = None
            retry_after = None
            failure_type = None
            retry_current_endpoint = True
            response = None

            try:
                acquired = _HTTP_REQUEST_LOCK.acquire(
                    timeout=max(remaining, 0.001)
                )
                if not acquired:
                    raise requests.Timeout(
                        "Overpass request budget exhausted."
                    )
                try:
                    _wait_for_endpoint_slot(endpoint, deadline)
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise requests.Timeout(
                            "Overpass request budget exhausted."
                        )
                    response = requests.post(
                        url,
                        data=data,
                        timeout=(
                            min(5, remaining),
                            min(REQUEST_TIMEOUT_SECONDS, remaining),
                        ),
                        headers=_http._get_http_headers(),
                        stream=True,
                        **ox.settings.requests_kwargs,
                    )
                finally:
                    _HTTP_REQUEST_LOCK.release()

                status_code = response.status_code
                if status_code in RETRYABLE_STATUS_CODES:
                    retry_after = _retry_after_seconds(
                        response.headers.get("Retry-After")
                    )
                    failure_type = f"http_{status_code}"
                elif not response.ok:
                    raise OverpassRequestError(
                        f"Overpass rejected the request (HTTP {status_code})."
                    )
                else:
                    try:
                        response_json = _decode_overpass_response(
                            response,
                            deadline,
                        )
                    except OverpassResponseError as error:
                        failure_type = str(error)
                        retry_current_endpoint = False
                    else:
                        data_timestamp = datetime.now(timezone.utc).isoformat(
                            timespec="seconds"
                        )
                        if ox.settings.use_cache:
                            _http._save_to_cache(
                                prepared_url,
                                response_json,
                                True,
                            )
                        _record_request_metadata(
                            cache_hit=False,
                            provider="OpenStreetMap Overpass",
                            data_timestamp=_osm_data_timestamp(response_json),
                            retrieved_at=data_timestamp,
                        )
                        _log_event(
                            "overpass_request",
                            attempt=attempt + 1,
                            endpoint_host=_endpoint_host(endpoint),
                            outcome="success",
                            status_code=status_code,
                        )
                        return response_json
            except OverpassResponseError as error:
                failure_type = str(error)
            except OverpassRequestError:
                raise
            except requests.RequestException as error:
                failure_type = type(error).__name__
            finally:
                if response is not None:
                    response.close()

            _log_event(
                "overpass_request",
                attempt=attempt + 1,
                endpoint_host=_endpoint_host(endpoint),
                failure_type=failure_type,
                outcome=(
                    "retryable_failure"
                    if retry_current_endpoint
                    else "rejected_response"
                ),
                status_code=status_code,
            )

            if not retry_current_endpoint:
                break

            if attempt + 1 >= MAX_ATTEMPTS_PER_ENDPOINT:
                break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                budget_exhausted = True
                break

            if (
                retry_after is not None
                and retry_after > MAX_RETRY_AFTER_SECONDS
            ):
                _log_event(
                    "overpass_retry_skipped",
                    endpoint_host=_endpoint_host(endpoint),
                    retry_after_seconds=round(retry_after, 3),
                    reason="retry_after_exceeds_wait_limit",
                )
                break

            delay = _retry_delay(attempt, retry_after)
            if delay >= remaining:
                _log_event(
                    "overpass_retry_skipped",
                    endpoint_host=_endpoint_host(endpoint),
                    reason="retry_delay_exceeds_remaining_budget",
                )
                break
            time.sleep(delay)

        if budget_exhausted:
            break

    _log_event(
        "overpass_request",
        endpoint_count=len(endpoints),
        outcome="unavailable",
        reason="request_budget_exhausted" if budget_exhausted else "providers_failed",
    )
    raise OverpassUnavailableError(UNAVAILABLE_MESSAGE)


def _request_with_failover(data):
    with overpass_request_budget() as deadline:
        return _request_with_failover_until(data, deadline)


@contextmanager
def overpass_request_policy():
    """Apply bounded retries and endpoint failover to OSMnx Overpass calls."""
    with _OVERPASS_POLICY_LOCK:
        original_request = _overpass._overpass_request
        _overpass._overpass_request = _request_with_failover
        try:
            yield
        finally:
            _overpass._overpass_request = original_request


def _cached_green_spaces(key):
    with _GREEN_SPACE_CACHE_LOCK:
        cached_entry = _GREEN_SPACE_CACHE.get(key)
        if cached_entry is None:
            return None

        cached_at_monotonic, cached_at, green_spaces, provenance = cached_entry
        if (
            time.monotonic() - cached_at_monotonic
            > GREEN_SPACE_CACHE_TTL_SECONDS
        ):
            del _GREEN_SPACE_CACHE[key]
            return None

        _GREEN_SPACE_CACHE.move_to_end(key)
        return (
            green_spaces.copy(deep=True),
            cached_at,
            provenance,
        )


def _cache_green_spaces(key, green_spaces, provenance):
    cached_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _GREEN_SPACE_CACHE_LOCK:
        _GREEN_SPACE_CACHE[key] = (
            time.monotonic(),
            cached_at,
            green_spaces.copy(deep=True),
            provenance,
        )
        _GREEN_SPACE_CACHE.move_to_end(key)
        while len(_GREEN_SPACE_CACHE) > MAX_GREEN_SPACE_CACHE_ENTRIES:
            _GREEN_SPACE_CACHE.popitem(last=False)


def fetch_green_spaces(
    latitude,
    longitude,
    distance=3000,
    cache_metrics=None,
):
    """Retrieve real OSM green-space features for a study area."""
    key = _study_area_key(latitude, longitude, distance)

    with overpass_area_lock(latitude, longitude, distance):
        cached = _cached_green_spaces(key)
        if cached is not None:
            green_spaces, cached_at, provenance = cached
            if cache_metrics is not None:
                cache_metrics["cache_hit"] = True
                cache_metrics["cache_layer"] = "memory"
                cache_metrics["data_source"] = {
                    **provenance,
                    "cache_state": "application_memory",
                    "cached_at": cached_at,
                }
            _log_event(
                "green_space_cache",
                cache_hit=True,
                feature_count=len(green_spaces),
            )
            return green_spaces

        if cache_metrics is not None:
            cache_metrics["cache_hit"] = False

        with capture_overpass_request_metadata() as request_records:
            with overpass_request_policy():
                green_spaces = ox.features_from_point(
                    center_point=(latitude, longitude),
                    tags=_GREEN_SPACE_TAGS,
                    dist=distance,
                )

        provenance = _summarize_request_metadata(request_records)

        if green_spaces.empty:
            green_spaces = gpd.GeoDataFrame(
                geometry=[],
                crs="EPSG:4326",
            )
        else:
            green_spaces = green_spaces[
                green_spaces.geometry.geom_type.isin(
                    ["Polygon", "MultiPolygon"]
                )
            ].copy()

        _cache_green_spaces(key, green_spaces, provenance)
        if cache_metrics is not None:
            cache_metrics["cache_hit"] = provenance["cache_state"] in {
                "http_cache",
                "mixed",
            }
            cache_metrics["cache_layer"] = provenance["cache_state"]
            cache_metrics["data_source"] = provenance
        _log_event(
            "green_space_cache",
            cache_hit=False,
            feature_count=len(green_spaces),
        )
        return green_spaces.copy(deep=True)
