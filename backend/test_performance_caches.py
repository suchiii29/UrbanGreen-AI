import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.cdse_download import (
    _band_manifest_matches,
    _write_band_manifest,
)
from backend.geospatial.accessibility import (
    OSMNX_CACHE_TTL_SECONDS,
    _expire_stale_osmnx_cache,
    ox,
)
from backend.geospatial.location_pipeline import (
    _crop_cache_matches,
    _write_crop_cache_manifest,
)
from backend.timing import timed_stage


class _RasterInfo:
    def __init__(self, count):
        self.count = count
        self.width = 10
        self.height = 10

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc_value, _traceback):
        return False


class TestPerformanceCaches(unittest.TestCase):
    def test_timing_log_is_structured_and_includes_stage_attributes(self):
        with self.assertLogs("urbangreen.timing", level="INFO") as captured:
            with timed_stage(
                "analysis",
                "band_cache",
                attributes={"cache_hit": True},
            ):
                pass

        record = json.loads(captured.records[0].getMessage())
        self.assertEqual(record["event"], "stage_timing")
        self.assertEqual(record["stage"], "band_cache")
        self.assertEqual(record["outcome"], "success")
        self.assertTrue(record["cache_hit"])

    def test_band_cache_requires_matching_scene_and_unchanged_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            product_dir = Path(temporary_directory) / "product-uuid"
            product_dir.mkdir()
            band_path = product_dir / "scene_B02_10m.jp2"
            band_path.write_bytes(b"band data")

            with patch(
                "backend.cdse_download._is_valid_band",
                return_value=True,
            ):
                _write_band_manifest(
                    product_dir,
                    "sentinel-scene",
                    "product-uuid",
                    ("B02",),
                )

                self.assertTrue(
                    _band_manifest_matches(
                        product_dir,
                        "sentinel-scene",
                        ("B02",),
                    )
                )
                self.assertFalse(
                    _band_manifest_matches(
                        product_dir,
                        "different-scene",
                        ("B02",),
                    )
                )

                band_path.write_bytes(b"changed band data")
                self.assertFalse(
                    _band_manifest_matches(
                        product_dir,
                        "sentinel-scene",
                        ("B02",),
                    )
                )

    def test_crop_cache_requires_exact_area_and_source_bands(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            product_dir = root / "product-uuid"
            product_dir.mkdir()
            for band in ("B02", "B03", "B04", "B08"):
                (product_dir / f"scene_{band}_10m.jp2").write_bytes(
                    f"{band} data".encode()
                )

            image_path = root / "bangalore_4band_10m.tif"
            image_path.write_bytes(b"cropped raster")
            _write_crop_cache_manifest(
                image_path,
                product_dir,
                "Bangalore",
                12.9767936,
                77.590082,
                2.0,
            )

            with patch(
                "backend.geospatial.location_pipeline.rasterio.open",
                return_value=_RasterInfo(count=4),
            ):
                self.assertTrue(
                    _crop_cache_matches(
                        image_path,
                        product_dir,
                        "Bangalore",
                        12.9767936,
                        77.590082,
                        2.0,
                    )
                )
                self.assertFalse(
                    _crop_cache_matches(
                        image_path,
                        product_dir,
                        "Bangalore",
                        12.98,
                        77.590082,
                        2.0,
                    )
                )

    def test_osmnx_cache_expiry_removes_only_stale_hashed_entries(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            cache_dir = Path(temporary_directory)
            stale_entry = cache_dir / (
                "0123456789abcdef0123456789abcdef01234567.json"
            )
            fresh_entry = cache_dir / (
                "abcdef0123456789abcdef0123456789abcdef01.json"
            )
            unrelated_json = cache_dir / "metadata.json"
            for path in (stale_entry, fresh_entry, unrelated_json):
                path.write_text("{}", encoding="utf-8")

            old_timestamp = time.time() - OSMNX_CACHE_TTL_SECONDS - 1
            os.utime(stale_entry, (old_timestamp, old_timestamp))

            with patch.object(ox.settings, "cache_folder", str(cache_dir)):
                self.assertEqual(_expire_stale_osmnx_cache(), 1)

            self.assertFalse(stale_entry.exists())
            self.assertTrue(fresh_entry.exists())
            self.assertTrue(unrelated_json.exists())
