import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend.app import main


class TestMapOutputPaths(unittest.TestCase):
    def test_ndvi_route_does_not_use_raw_location_in_filename(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            project_root = Path(temporary_directory)
            locations_dir = (
                project_root
                / "data"
                / "satellite"
                / "processed"
                / "locations"
            )
            (locations_dir / "secret" / "product").mkdir(parents=True)
            (project_root / "secret_ndvi.png").write_bytes(b"not an image")

            with patch.object(main, "PROJECT_ROOT", project_root):
                with self.assertRaises(HTTPException) as raised:
                    main.location_ndvi_map(location="../../secret")

            self.assertEqual(raised.exception.status_code, 404)

    def test_map_lookup_rejects_candidate_outside_product_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            project_root = Path(temporary_directory)
            locations_dir = (
                project_root
                / "data"
                / "satellite"
                / "processed"
                / "locations"
            )
            product_dir = locations_dir / "Bengaluru" / "product"
            product_dir.mkdir(parents=True)
            outside_file = project_root / "outside.png"
            outside_file.write_bytes(b"not an image")

            with patch.object(main, "PROJECT_ROOT", project_root):
                with self.assertRaises(HTTPException) as raised:
                    main.get_location_output(
                        "Bengaluru",
                        "../../../../../../outside.png",
                    )

            self.assertEqual(raised.exception.status_code, 404)
            self.assertTrue(outside_file.is_file())

    def test_map_lookup_returns_valid_output_within_product_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            project_root = Path(temporary_directory)
            output = (
                project_root
                / "data"
                / "satellite"
                / "processed"
                / "locations"
                / "Bengaluru"
                / "product"
                / "bengaluru_ndvi.png"
            )
            output.parent.mkdir(parents=True)
            output.write_bytes(b"valid output")

            with patch.object(main, "PROJECT_ROOT", project_root):
                result = main.location_ndvi_map(location="Bengaluru")

            self.assertEqual(Path(result.path).resolve(), output.resolve())


if __name__ == "__main__":
    unittest.main()
