import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from backend.cdse_download import download_file, get_json


class TestCdseRequestRetries(unittest.IsolatedAsyncioTestCase):
    async def test_odata_request_retries_transient_status(self):
        requests_seen = 0

        async def handler(request):
            nonlocal requests_seen
            requests_seen += 1
            if requests_seen == 1:
                return httpx.Response(
                    503,
                    headers={"Retry-After": "0"},
                    request=request,
                )
            return httpx.Response(200, json={"value": []}, request=request)

        with patch(
            "backend.cdse_download.asyncio.sleep",
            new_callable=AsyncMock,
        ) as sleep:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
            ) as client:
                result = await get_json(
                    client,
                    "https://catalogue.example.test/products",
                    {},
                )

        self.assertEqual(result, {"value": []})
        self.assertEqual(requests_seen, 2)
        sleep.assert_awaited_once()

    async def test_band_download_retries_and_atomically_writes_success(self):
        requests_seen = 0

        async def handler(request):
            nonlocal requests_seen
            requests_seen += 1
            if requests_seen == 1:
                return httpx.Response(
                    502,
                    headers={"Retry-After": "0"},
                    request=request,
                )
            return httpx.Response(200, content=b"band-data", request=request)

        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "B02_10m.jp2"
            with patch(
                "backend.cdse_download.asyncio.sleep",
                new_callable=AsyncMock,
            ) as sleep:
                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(handler),
                ) as client:
                    byte_count = await download_file(
                        client,
                        "https://download.example.test/band",
                        {},
                        destination,
                    )

            self.assertEqual(byte_count, len(b"band-data"))
            self.assertEqual(destination.read_bytes(), b"band-data")
            self.assertEqual(requests_seen, 2)
            sleep.assert_awaited_once()
            self.assertEqual(list(Path(temporary_directory).glob("*.part")), [])

    async def test_non_transient_download_error_is_not_retried(self):
        requests_seen = 0

        async def handler(request):
            nonlocal requests_seen
            requests_seen += 1
            return httpx.Response(404, request=request)

        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "B02_10m.jp2"
            destination.write_bytes(b"existing-file")
            with patch(
                "backend.cdse_download.asyncio.sleep",
                new_callable=AsyncMock,
            ) as sleep:
                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(handler),
                ) as client:
                    with self.assertRaises(httpx.HTTPStatusError):
                        await download_file(
                            client,
                            "https://download.example.test/missing",
                            {},
                            destination,
                        )

            self.assertEqual(requests_seen, 1)
            self.assertEqual(destination.read_bytes(), b"existing-file")
            sleep.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
