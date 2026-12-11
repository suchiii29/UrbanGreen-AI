import json
import os
import tempfile
import threading
import time
import unittest
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import networkx as nx
import requests
from fastapi import HTTPException
from shapely.geometry import box

from backend.app import main
from backend.geospatial import accessibility, park_data


class _FakeResponse:
    def __init__(
        self,
        status_code,
        payload=None,
        headers=None,
        body=None,
    ):
        self.status_code = status_code
        self.body = (
            json.dumps(payload).encode()
            if body is None and payload is not None
            else body or b""
        )
        self.headers = dict(headers or {})
        if payload is not None or body is not None:
            self.headers.setdefault("Content-Type", "application/json")
            self.headers.setdefault("Content-Length", str(len(self.body)))
        self.ok = status_code < 400
        self.reason = "test response"

    def iter_content(self, chunk_size):
        for offset in range(0, len(self.body), chunk_size):
            yield self.body[offset : offset + chunk_size]

    def close(self):
        pass


def _sample_green_spaces():
    return gpd.GeoDataFrame(
        {"name": ["Test Park"]},
        geometry=[box(76.999, 11.999, 77.002, 12.001)],
        crs="EPSG:4326",
    )


class TestOverpassResilience(unittest.TestCase):
    def setUp(self):
        self.endpoints = (
            "https://primary.test/api,"
            "https://secondary.test/api"
        )
        self.cache_patches = (
            patch.object(park_data._http, "_retrieve_from_cache", return_value=None),
            patch.object(park_data._http, "_save_to_cache"),
            patch.object(park_data, "_wait_for_endpoint_slot"),
            patch.object(park_data, "_GREEN_SPACE_CACHE", OrderedDict()),
        )
        for cache_patch in self.cache_patches:
            cache_patch.start()
            self.addCleanup(cache_patch.stop)

    def _request(self):
        return park_data._request_with_failover(
            OrderedDict(data="[out:json];node(1);out;")
        )

    def test_default_endpoints_use_current_compatible_alternative(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(
                park_data.ox.settings,
                "overpass_url",
                "https://primary.test/api",
            ),
        ):
            endpoints = park_data.get_overpass_endpoints()

        self.assertEqual(
            endpoints,
            (
                "https://primary.test/api",
                "https://overpass.private.coffee/api",
            ),
        )

    def test_successful_overpass_response_is_parsed_and_cached(self):
        payload = {"elements": [{"type": "node", "id": 1}]}
        with (
            park_data.capture_overpass_request_metadata() as records,
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                return_value=_FakeResponse(200, payload),
            ) as post,
            patch.object(park_data._http, "_save_to_cache") as save_cache,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(
            post.call_args.args[0],
            "https://primary.test/api/interpreter",
        )
        self.assertEqual(records[0]["cache_hit"], False)
        self.assertIsNotNone(records[0]["retrieved_at"])
        self.assertTrue(post.call_args.kwargs["stream"])
        self.assertLessEqual(
            max(post.call_args.kwargs["timeout"]),
            park_data.REQUEST_TIMEOUT_SECONDS,
        )
        save_cache.assert_called_once()

    def test_http_cached_response_reports_cache_timestamp(self):
        payload = {"elements": [{"type": "node", "id": 1}]}
        cache_timestamp = 1_798_900_000
        with tempfile.TemporaryDirectory() as temporary_directory:
            cache_path = Path(temporary_directory) / "overpass-response.json"
            with cache_path.open("w", encoding="utf-8") as cache_file:
                json.dump(payload, cache_file)
            os.utime(cache_path, (cache_timestamp, cache_timestamp))

            with (
                patch.dict(os.environ, {
                    "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
                }),
                patch.object(
                    park_data._http,
                    "_retrieve_from_cache",
                    return_value=payload,
                ),
                patch.object(
                    park_data._http,
                    "_resolve_cache_filepath",
                    return_value=cache_path,
                ),
                park_data.capture_overpass_request_metadata() as records,
            ):
                result = self._request()

        self.assertEqual(result, payload)
        self.assertTrue(records[0]["cache_hit"])
        self.assertEqual(
            records[0]["retrieved_at"],
            datetime.fromtimestamp(
                cache_timestamp,
                timezone.utc,
            ).isoformat(timespec="seconds"),
        )

    def test_429_retries_same_endpoint_and_succeeds(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(429, headers={"Retry-After": "0"}),
                    _FakeResponse(200, payload),
                ],
            ) as post,
            patch.object(park_data.time, "sleep"),
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            [call.args[0] for call in post.call_args_list],
            ["https://primary.test/api/interpreter"] * 2,
        )

    def test_502_retries_same_endpoint_and_succeeds(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(502),
                    _FakeResponse(200, payload),
                ],
            ) as post,
            patch.object(park_data.time, "sleep"),
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)

    def test_timeout_retries_with_bounded_timeout(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    requests.Timeout("private connection detail"),
                    _FakeResponse(200, payload),
                ],
            ) as post,
            patch.object(park_data.time, "sleep"),
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)
        timeout = post.call_args.kwargs["timeout"]
        self.assertLessEqual(max(timeout), park_data.REQUEST_TIMEOUT_SECONDS)

    def test_malformed_json_skips_endpoint_and_fails_over(self):
        payload = {"elements": [{"type": "node", "id": 2}]}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(
                        200,
                        headers={
                            "Content-Type": "application/json",
                            "Content-Length": "10",
                        },
                        body=b'{"elements":',
                    ),
                    _FakeResponse(200, payload),
                ],
            ) as post,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            [call.args[0] for call in post.call_args_list],
            [
                "https://primary.test/api/interpreter",
                "https://secondary.test/api/interpreter",
            ],
        )

    def test_non_json_content_type_fails_over_without_parsing_body(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(
                        200,
                        headers={"Content-Type": "text/html"},
                        body=b"<html>not an Overpass result</html>",
                    ),
                    _FakeResponse(200, payload),
                ],
            ) as post,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)

    def test_declared_oversized_response_is_rejected(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(
                        200,
                        headers={
                            "Content-Type": "application/json",
                            "Content-Length": str(
                                park_data.MAX_OVERPASS_RESPONSE_BYTES + 1
                            ),
                        },
                        body=b'{"elements":[]}',
                    ),
                    _FakeResponse(200, payload),
                ],
            ) as post,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)

    def test_chunked_oversized_response_is_rejected(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(park_data, "MAX_OVERPASS_RESPONSE_BYTES", 16),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(
                        200,
                        headers={
                            "Content-Type": "application/json",
                            "Content-Length": "16",
                        },
                        body=b'{"elements":[  ]}',
                    ),
                    _FakeResponse(200, payload),
                ],
            ) as post,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)

    def test_invalid_json_structure_fails_over(self):
        payload = {"elements": [{"type": "node", "id": 2}]}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(200, {"elements": ["not-an-element"]}),
                    _FakeResponse(200, payload),
                ],
            ) as post,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)

    def test_retry_after_moves_to_alternative_without_early_retry(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(
                        503,
                        headers={"Retry-After": "120"},
                    ),
                    _FakeResponse(200, payload),
                ],
            ) as post,
            patch.object(park_data.time, "sleep") as sleep,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            post.call_args_list[1].args[0],
            "https://secondary.test/api/interpreter",
        )
        sleep.assert_not_called()

    def test_connection_error_uses_bounded_jittered_retry(self):
        payload = {"elements": []}
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    requests.ConnectionError("private connection detail"),
                    _FakeResponse(200, payload),
                ],
            ) as post,
            patch.object(park_data.random, "uniform", return_value=1.25),
            patch.object(park_data.time, "sleep") as sleep,
        ):
            result = self._request()

        self.assertEqual(result, payload)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1.25)

    def test_exhausted_endpoints_raise_sanitized_unavailable_error(self):
        with (
            patch.dict(os.environ, {
                "URBANGREEN_OVERPASS_ENDPOINTS": self.endpoints,
            }),
            patch.object(
                park_data.requests,
                "post",
                side_effect=[
                    _FakeResponse(502),
                    _FakeResponse(502),
                    _FakeResponse(503),
                    _FakeResponse(504),
                ],
            ) as post,
            patch.object(park_data.time, "sleep"),
        ):
            with self.assertRaises(
                park_data.OverpassUnavailableError
            ) as raised:
                self._request()

        self.assertEqual(post.call_count, 4)
        self.assertIn("temporarily unavailable", str(raised.exception))
        self.assertNotIn("<html", str(raised.exception).lower())

    def test_cached_green_spaces_are_reused_when_overpass_is_down(self):
        green_spaces = _sample_green_spaces()
        with patch.object(
            park_data.ox,
            "features_from_point",
            return_value=green_spaces,
        ) as feature_request:
            first_result = park_data.fetch_green_spaces(12.0, 77.0, 3000)
            feature_request.side_effect = park_data.OverpassUnavailableError(
                park_data.UNAVAILABLE_MESSAGE
            )
            metrics = {}
            second_result = park_data.fetch_green_spaces(
                12.0,
                77.0,
                3000,
                cache_metrics=metrics,
            )

        self.assertEqual(len(first_result), 1)
        self.assertEqual(len(second_result), 1)
        self.assertTrue(metrics["cache_hit"])
        self.assertEqual(metrics["cache_layer"], "memory")
        self.assertEqual(
            metrics["data_source"]["cache_state"],
            "application_memory",
        )
        self.assertIsNotNone(metrics["data_source"]["cached_at"])
        feature_request.assert_called_once()

    def test_concurrent_same_area_requests_share_one_fetch(self):
        green_spaces = _sample_green_spaces()
        call_count = 0
        call_lock = threading.Lock()

        def delayed_fetch(*_args, **_kwargs):
            nonlocal call_count
            with call_lock:
                call_count += 1
            time.sleep(0.05)
            return green_spaces

        with patch.object(
            park_data.ox,
            "features_from_point",
            side_effect=delayed_fetch,
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(
                    executor.map(
                        lambda _index: park_data.fetch_green_spaces(
                            12.0,
                            77.0,
                            3000,
                        ),
                        range(2),
                    )
                )

        self.assertEqual(call_count, 1)
        self.assertEqual([len(result) for result in results], [1, 1])

    def test_normal_accessibility_analysis_keeps_success_response_shape(self):
        graph = nx.MultiDiGraph()
        graph.graph["crs"] = "EPSG:4326"
        graph.add_node(1, x=77.0, y=12.0)
        graph.add_node(2, x=77.001, y=12.0)
        graph.add_edge(1, 2, length=100.0)
        graph.add_edge(2, 1, length=100.0)

        with (
            patch.object(accessibility, "_expire_stale_osmnx_cache", return_value=0),
            patch.object(accessibility.ox, "graph_from_point", return_value=graph),
            patch.object(
                accessibility,
                "fetch_green_spaces",
                return_value=_sample_green_spaces(),
            ),
        ):
            result = accessibility.analyse_green_accessibility(12.0, 77.0, 3000)

        self.assertEqual(result["statistics"]["total_locations"], 2)
        self.assertEqual(result["statistics"]["total_green_spaces"], 1)
        self.assertIn("timings_seconds", result)

    def test_api_returns_safe_503_when_all_overpass_endpoints_fail(self):
        with patch.object(
            main,
            "analyse_green_accessibility",
            side_effect=park_data.OverpassUnavailableError(
                park_data.UNAVAILABLE_MESSAGE
            ),
        ):
            with self.assertRaises(HTTPException) as raised:
                main.get_green_accessibility(
                    city_name="Bengaluru",
                    latitude=12.0,
                    longitude=77.0,
                    distance=3000,
                )

        self.assertEqual(raised.exception.status_code, 503)
        self.assertNotIn("<html", raised.exception.detail.lower())

    def test_api_success_response_contract_is_unchanged(self):
        statistics = {"total_locations": 2, "total_green_spaces": 1}
        data_sources = {
            "walking_network": {
                "provider": "OpenStreetMap Overpass",
                "cache_state": "http_cache",
                "retrieved_at": "2026-12-10T00:00:00+00:00",
                "data_timestamp": "2026-12-09T23:59:00Z",
            },
            "green_spaces": {
                "provider": "OpenStreetMap Overpass",
                "cache_state": "live",
                "retrieved_at": "2026-12-10T00:00:00+00:00",
                "data_timestamp": "2026-12-09T23:59:00Z",
            },
        }
        with patch.object(
            main,
            "analyse_green_accessibility",
            return_value={
                "statistics": statistics,
                "timings_seconds": {"walking_network_download": 0.1},
                "data_sources": data_sources,
            },
        ):
            result = main.get_green_accessibility(
                city_name="Bengaluru",
                latitude=12.0,
                longitude=77.0,
                distance=3000,
            )

        self.assertEqual(result["city"], "Bengaluru")
        self.assertEqual(result["statistics"], statistics)
        self.assertEqual(result["data_sources"], data_sources)
        self.assertIn("timings_seconds", result)
        self.assertEqual(
            result["message"],
            "Green-space accessibility analysis completed successfully.",
        )


if __name__ == "__main__":
    unittest.main()
