import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import rasterio
import torch
from rasterio.transform import from_origin

from backend.ml import predict_landcover


class _MPSUnsupportedModel(torch.nn.Module):
    def forward(self, image):
        if image.device.type == "mps":
            raise RuntimeError("unsupported MPS operation")
        logits = torch.zeros(
            (1, 5, image.shape[2], image.shape[3]),
            device=image.device,
        )
        logits[:, 1] = 1
        return logits


class TestMLDeviceSelection(unittest.TestCase):
    def test_cpu_preference_forces_cpu_even_when_mps_is_available(self):
        with patch(
            "backend.ml.predict_landcover.torch.backends.mps.is_available",
            return_value=True,
        ):
            self.assertEqual(
                predict_landcover.resolve_ml_device("cpu"),
                torch.device("cpu"),
            )

    def test_auto_selects_mps_when_available_and_cpu_otherwise(self):
        with patch(
            "backend.ml.predict_landcover.torch.backends.mps.is_available",
            return_value=True,
        ):
            self.assertEqual(
                predict_landcover.resolve_ml_device("auto"),
                torch.device("mps"),
            )

        with patch(
            "backend.ml.predict_landcover.torch.backends.mps.is_available",
            return_value=False,
        ):
            self.assertEqual(
                predict_landcover.resolve_ml_device("auto"),
                torch.device("cpu"),
            )

    def test_explicit_mps_selects_mps_when_available(self):
        with patch(
            "backend.ml.predict_landcover.torch.backends.mps.is_available",
            return_value=True,
        ):
            self.assertEqual(
                predict_landcover.resolve_ml_device("mps"),
                torch.device("mps"),
            )

    def test_explicit_mps_falls_back_when_unavailable(self):
        with patch(
            "backend.ml.predict_landcover.torch.backends.mps.is_available",
            return_value=False,
        ), self.assertLogs(
            "backend.ml.predict_landcover",
            level="WARNING",
        ):
            self.assertEqual(
                predict_landcover.resolve_ml_device("mps"),
                torch.device("cpu"),
            )

    def test_invalid_preference_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "auto, cpu, mps"):
            predict_landcover.resolve_ml_device("cuda")

    def test_model_loading_failure_on_mps_retries_on_cpu(self):
        model = object()
        with (
            patch.object(
                predict_landcover,
                "DEVICE",
                torch.device("mps"),
            ),
            patch.object(predict_landcover, "REQUESTED_DEVICE", "mps"),
            patch.object(predict_landcover, "_MODEL_CACHE", None),
            patch.object(predict_landcover, "_MODEL_DEVICE", None),
            patch.object(
                predict_landcover,
                "build_prediction_model",
                side_effect=[RuntimeError("unsupported MPS operation"), model],
            ),
            patch.object(torch, "set_num_threads"),
            self.assertLogs(
                "backend.ml.predict_landcover",
                level="WARNING",
            ),
        ):
            self.assertIs(predict_landcover.load_prediction_model(), model)
            self.assertEqual(
                predict_landcover._MODEL_DEVICE,
                torch.device("cpu"),
            )

    def test_mps_inference_failure_retries_on_cpu(self):
        model = _MPSUnsupportedModel()
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_path = root / "four_band.tif"
            with rasterio.open(
                input_path,
                "w",
                driver="GTiff",
                width=8,
                height=8,
                count=4,
                dtype="uint16",
                crs="EPSG:32643",
                transform=from_origin(500000, 1500000, 10, 10),
            ) as destination:
                destination.write(np.ones((4, 8, 8), dtype=np.uint16))

            with (
                patch.object(predict_landcover, "REQUESTED_DEVICE", "mps"),
                patch.object(predict_landcover, "_MODEL_CACHE", model),
                patch.object(
                    predict_landcover,
                    "_MODEL_DEVICE",
                    torch.device("mps"),
                ),
                patch.object(
                    predict_landcover,
                    "load_prediction_model",
                    return_value=model,
                ),
                patch.object(torch, "set_num_threads"),
                self.assertLogs(
                    "backend.ml.predict_landcover",
                    level="WARNING",
                ),
            ):
                timings = predict_landcover.main(
                    input_path=input_path,
                    output_dir=root / "outputs",
                )
                self.assertEqual(
                    predict_landcover._MODEL_DEVICE,
                    torch.device("cpu"),
                )

            self.assertIn("inference", timings)
            self.assertTrue(
                (root / "outputs" / "landcover_prediction.tif").is_file()
            )


if __name__ == "__main__":
    unittest.main()
