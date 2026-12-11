import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
import httpx

from backend.app import main


class TestCorsConfiguration(unittest.TestCase):
    def test_defaults_keep_local_development_origins(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                main.get_cors_origins(),
                list(main.DEFAULT_CORS_ORIGINS),
            )

    def test_configured_origins_are_exact_and_deduplicated(self):
        with patch.dict(
            os.environ,
            {
                "URBANGREEN_CORS_ORIGINS": (
                    "https://app.example, https://app.example/"
                )
            },
            clear=True,
        ):
            self.assertEqual(
                main.get_cors_origins(),
                ["https://app.example"],
            )

    def test_wildcards_and_paths_are_rejected(self):
        for value in ("*", "https://*.example", "https://app.example/path"):
            with self.subTest(value=value), patch.dict(
                os.environ,
                {"URBANGREEN_CORS_ORIGINS": value},
                clear=True,
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "exact HTTP\\(S\\) origins",
                ):
                    main.get_cors_origins()


class TestSafeApiErrors(unittest.IsolatedAsyncioTestCase):
    async def test_location_analysis_error_does_not_expose_exception_text(self):
        with patch.object(
            main,
            "analyse_location",
            side_effect=RuntimeError("private path and token-like details"),
        ):
            with self.assertRaises(HTTPException) as raised:
                await main.analyse_location_endpoint(
                    location="Bengaluru",
                    latitude=12.97,
                    longitude=77.59,
                )

        self.assertEqual(raised.exception.status_code, 500)
        self.assertEqual(raised.exception.detail, "Location analysis failed.")
        self.assertNotIn("private path", raised.exception.detail)

    async def test_satellite_http_error_has_safe_client_message(self):
        import httpx

        request = httpx.Request("GET", "https://example.test/private")
        response = httpx.Response(502, request=request, text="private body")
        error = httpx.HTTPStatusError(
            "private response details",
            request=request,
            response=response,
        )
        with patch.object(
            main,
            "analyse_location",
            side_effect=error,
        ):
            with self.assertRaises(HTTPException) as raised:
                await main.analyse_location_endpoint(
                    location="Bengaluru",
                    latitude=12.97,
                    longitude=77.59,
                )

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(
            raised.exception.detail,
            "Satellite data request failed.",
        )
        self.assertNotIn("private", raised.exception.detail)

    def test_flood_analysis_error_does_not_expose_exception_text(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            landcover_file = root / "landcover.tif"
            dem_file = root / "dem.tif"
            landcover_file.touch()
            dem_file.touch()

            with (
                patch.object(main, "FLOOD_LANDCOVER_FILE", landcover_file),
                patch.object(main, "FLOOD_DEM_FILE", dem_file),
                patch.object(
                    main,
                    "generate_flood_susceptibility",
                    side_effect=RuntimeError("private path details"),
                ),
                self.assertRaises(HTTPException) as raised,
            ):
                main.get_flood_susceptibility()

        self.assertEqual(raised.exception.status_code, 500)
        self.assertEqual(
            raised.exception.detail,
            "Flood susceptibility analysis failed.",
        )
        self.assertNotIn("private path", raised.exception.detail)


class TestAnalysisProtection(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_satellite_analysis_is_rejected_and_released(self):
        started = asyncio.Event()
        finish = asyncio.Event()

        async def wait_for_finish(**_kwargs):
            started.set()
            await finish.wait()
            return {"status": "complete"}

        with patch.object(main, "analyse_location", side_effect=wait_for_finish):
            first_request = asyncio.create_task(
                main.analyse_location_endpoint(
                    location="Bengaluru",
                    latitude=12.97,
                    longitude=77.59,
                )
            )
            await asyncio.wait_for(started.wait(), timeout=1)

            try:
                with self.assertRaises(HTTPException) as raised:
                    await main.analyse_location_endpoint(
                        location="Mysuru",
                        latitude=12.3,
                        longitude=76.6,
                    )

                self.assertEqual(raised.exception.status_code, 429)
                self.assertEqual(
                    raised.exception.headers["Retry-After"],
                    str(main.ANALYSIS_RETRY_AFTER_SECONDS),
                )
            finally:
                finish.set()

            self.assertEqual(await first_request, {"status": "complete"})

        self.assertFalse(main._SATELLITE_ANALYSIS_LOCK.locked())

    async def test_accessibility_rejects_out_of_range_coordinates(self):
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.get(
                "/api/v1/green-accessibility",
                params={
                    "city_name": "Bengaluru",
                    "latitude": 91,
                    "longitude": 77.59,
                    "distance": 1000,
                },
            )

        self.assertEqual(response.status_code, 422)

    async def test_accessibility_rejects_unbounded_network_distance(self):
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.get(
                "/api/v1/green-accessibility",
                params={
                    "city_name": "Bengaluru",
                    "latitude": 12.97,
                    "longitude": 77.59,
                    "distance": 10001,
                },
            )

        self.assertEqual(response.status_code, 422)

    async def test_urban_heat_rejects_invalid_coordinates_before_analysis(self):
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "analyse_urban_heat") as analyse:
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://test",
            ) as client:
                response = await client.get(
                    "/api/v1/urban-heat",
                    params={
                        "city_name": "Bengaluru",
                        "latitude": 91,
                        "longitude": 77.59,
                    },
                )

        self.assertEqual(response.status_code, 422)
        analyse.assert_not_called()

    async def test_urban_heat_rejects_reversed_dates_before_analysis(self):
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "analyse_urban_heat") as analyse:
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://test",
            ) as client:
                response = await client.get(
                    "/api/v1/urban-heat",
                    params={
                        "city_name": "Bengaluru",
                        "latitude": 12.97,
                        "longitude": 77.59,
                        "start_date": "2026-03-01",
                        "end_date": "2026-02-01",
                    },
                )

        self.assertEqual(response.status_code, 400)
        analyse.assert_not_called()


if __name__ == "__main__":
    unittest.main()
