import argparse
import json
import logging
import os
import threading
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
import torch
from dotenv import load_dotenv
from matplotlib.colors import ListedColormap
from matplotlib.patches import Patch

from backend.ml.train_unet import UNet
from backend.timing import timed_stage


logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

MODEL_FILE = (
    PROJECT_ROOT / "data" / "models" / "unet_yelahanka_4band.pth"
)

CPU_THREAD_COUNT = min(4, os.cpu_count() or 1)
MPS_THREAD_COUNT = min(2, os.cpu_count() or 1)


def resolve_ml_device(preference=None):
    requested = (
        preference
        if preference is not None
        else os.environ.get("URBANGREEN_ML_DEVICE", "auto")
    )
    requested = requested.strip().lower()
    if requested not in {"auto", "cpu", "mps"}:
        raise ValueError(
            "URBANGREEN_ML_DEVICE must be one of: auto, cpu, mps."
        )

    if requested == "cpu":
        return torch.device("cpu")

    if torch.backends.mps.is_available():
        return torch.device("mps")

    if requested == "mps":
        logger.warning(
            "URBANGREEN_ML_DEVICE=mps requested but MPS is unavailable; "
            "using CPU."
        )
    return torch.device("cpu")


REQUESTED_DEVICE = (
    os.environ.get("URBANGREEN_ML_DEVICE", "auto").strip().lower()
)
DEVICE = resolve_ml_device(REQUESTED_DEVICE)
_MODEL_CACHE = None
_MODEL_DEVICE = None
_MODEL_LOCK = threading.RLock()

logger.info(
    "U-Net device configuration: %s",
    json.dumps(
        {
            "event": "ml_device_selection",
            "requested_device": REQUESTED_DEVICE,
            "selected_device": DEVICE.type,
            "mps_available": torch.backends.mps.is_available(),
            "cpu_threads": CPU_THREAD_COUNT,
            "mps_threads": MPS_THREAD_COUNT,
        },
        sort_keys=True,
    ),
)

CLASS_NAMES = {
    0: "Ignored",
    1: "Vegetation",
    2: "Built-up",
    3: "Water",
    4: "Bare land",
}

COLORS = [
    "#bdbdbd",
    "#239b56",
    "#d73027",
    "#2c7fb8",
    "#d8b365",
]


def build_prediction_model(device):
    if not MODEL_FILE.exists():
        raise FileNotFoundError(
            f"Model checkpoint not found: {MODEL_FILE}"
        )

    checkpoint = torch.load(
        MODEL_FILE,
        map_location="cpu",
        weights_only=True,
    )

    if checkpoint["input_channels"] != 4:
        raise ValueError("Model must accept four input channels.")

    model = UNet(
        in_channels=checkpoint["input_channels"],
        num_classes=checkpoint["num_classes"],
        base=checkpoint["base_channels"],
    )
    model.load_state_dict(checkpoint["model_state_dict"])
    model = model.to(device)
    model.eval()
    return model


def _configure_torch_threads(device):
    thread_count = (
        MPS_THREAD_COUNT if device.type == "mps" else CPU_THREAD_COUNT
    )
    if torch.get_num_threads() != thread_count:
        torch.set_num_threads(thread_count)


def _fallback_model_to_cpu(model, error, stage):
    global _MODEL_CACHE, _MODEL_DEVICE

    _configure_torch_threads(torch.device("cpu"))
    _MODEL_CACHE = model.to("cpu")
    _MODEL_DEVICE = torch.device("cpu")
    logger.warning(
        "%s",
        json.dumps(
            {
                "event": "ml_device_fallback",
                "from_device": "mps",
                "to_device": "cpu",
                "stage": stage,
                "error_type": type(error).__name__,
            },
            sort_keys=True,
        ),
    )
    return _MODEL_CACHE


def load_prediction_model(timings=None):
    global _MODEL_CACHE, _MODEL_DEVICE

    cache_metrics = {
        "cache_hit": _MODEL_CACHE is not None,
        "requested_device": REQUESTED_DEVICE,
        "device": DEVICE.type,
    }
    with timed_stage(
        "unet_prediction",
        "model_loading",
        timings,
        cache_metrics,
    ):
        with _MODEL_LOCK:
            if _MODEL_CACHE is not None:
                cache_metrics["cache_hit"] = True
                cache_metrics["device"] = _MODEL_DEVICE.type
                return _MODEL_CACHE

            _configure_torch_threads(DEVICE)

            try:
                _MODEL_CACHE = build_prediction_model(DEVICE)
                _MODEL_DEVICE = DEVICE
            except (RuntimeError, NotImplementedError) as error:
                if DEVICE.type != "mps":
                    raise
                cpu_device = torch.device("cpu")
                _configure_torch_threads(cpu_device)
                _MODEL_CACHE = build_prediction_model(cpu_device)
                _MODEL_DEVICE = torch.device("cpu")
                cache_metrics["device"] = "cpu"
                cache_metrics["fallback"] = type(error).__name__
                logger.warning(
                    "%s",
                    json.dumps(
                        {
                            "event": "ml_device_fallback",
                            "from_device": "mps",
                            "to_device": "cpu",
                            "stage": "model_loading",
                            "error_type": type(error).__name__,
                        },
                        sort_keys=True,
                    ),
                )

            cache_metrics["cache_hit"] = False
            cache_metrics["device"] = _MODEL_DEVICE.type
            print(
                f"Loaded model: {MODEL_FILE.name} "
                f"(device={_MODEL_DEVICE.type})"
            )

            return _MODEL_CACHE


def main(input_path=None, output_dir=None):
  timings = {}
  if input_path is None:
    parser = argparse.ArgumentParser(
        description="Predict land cover from four-band satellite imagery."
    )

    parser.add_argument(
        "--input",
        required=True,
        help="Path to the four-band satellite GeoTIFF."
    )

    parser.add_argument(
        "--output-dir",
        default=None,
        help="Directory for prediction outputs."
    )

    args = parser.parse_args()
  else:
    args = argparse.Namespace(
        input=str(input_path),
        output_dir=output_dir,
    )

    input_path = Path(args.input).resolve()

    if not input_path.exists():
        raise FileNotFoundError(
            f"Satellite image not found: {input_path}"
        )

    if not MODEL_FILE.exists():
        raise FileNotFoundError(
            f"Model checkpoint not found: {MODEL_FILE}"
        )

    output_dir = (
        Path(args.output_dir).resolve()
        if args.output_dir
        else input_path.parent
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    output_raster = output_dir / "landcover_prediction.tif"
    output_map = output_dir / "landcover_prediction.png"

    # --------------------------------------------------
    # 1. LOAD FOUR-BAND IMAGE
    # Band order: B02, B03, B04, B08
    # --------------------------------------------------

    with timed_stage(
        "unet_prediction",
        "model_input_read",
        timings,
    ):
        with rasterio.open(input_path) as src:
            if src.count != 4:
                raise ValueError(
                    f"Expected four bands, but found {src.count}."
                )

            profile = src.profile.copy()
            image = src.read().astype(np.float32) / 10000.0

            print(f"Input image: {input_path}")
            print(f"Image dimensions: {src.width} x {src.height}")
            print(f"Input bands: {src.count}")
            print(f"Coordinate system: {src.crs}")

    if not np.isfinite(image).all():
        raise ValueError("Input contains invalid or non-finite values.")

    image_tensor = torch.from_numpy(image).unsqueeze(0)

    # --------------------------------------------------
    # 2. LOAD TRAINED MODEL
    # --------------------------------------------------

    model = load_prediction_model(timings)

   

    # --------------------------------------------------
    # 3. PREDICT LAND COVER
    # --------------------------------------------------

    inference_metrics = {
        "requested_device": REQUESTED_DEVICE,
        "device": _MODEL_DEVICE.type,
    }
    with timed_stage(
        "unet_prediction",
        "inference",
        timings,
        inference_metrics,
    ):
        with _MODEL_LOCK:
            active_device = _MODEL_DEVICE
            inference_metrics["device"] = active_device.type
            try:
                with timed_stage(
                    "unet_prediction",
                    "input_transfer",
                    timings,
                    inference_metrics,
                ):
                    device_input = image_tensor.to(active_device)
            except (RuntimeError, NotImplementedError) as error:
                if active_device.type != "mps":
                    raise
                model = _fallback_model_to_cpu(
                    model,
                    error,
                    "input_transfer",
                )
                active_device = _MODEL_DEVICE
                inference_metrics["device"] = active_device.type
                inference_metrics["fallback"] = type(error).__name__
                device_input = image_tensor

            try:
                with torch.inference_mode():
                    logits = model(device_input)
                    prediction = (
                        logits.argmax(dim=1)
                        .squeeze(0)
                        .cpu()
                        .numpy()
                        .astype(np.uint8)
                    )
            except (RuntimeError, NotImplementedError) as error:
                if active_device.type != "mps":
                    raise
                model = _fallback_model_to_cpu(
                    model,
                    error,
                    "inference",
                )
                inference_metrics["device"] = "cpu"
                inference_metrics["fallback"] = type(error).__name__
                with torch.inference_mode():
                    logits = model(image_tensor)
                    prediction = (
                        logits.argmax(dim=1)
                        .squeeze(0)
                        .cpu()
                        .numpy()
                        .astype(np.uint8)
                    )

    # --------------------------------------------------
    # 4. SAVE PREDICTION RASTER
    # --------------------------------------------------

    profile.update(
        driver="GTiff",
        dtype="uint8",
        count=1,
        nodata=0,
        compress="deflate",
    )

    with timed_stage(
        "unet_prediction",
        "prediction_raster_write",
        timings,
    ):
        with rasterio.open(output_raster, "w", **profile) as dst:
            dst.write(prediction, 1)
            dst.set_band_description(
                1, "Four-band U-Net predicted land-cover class"
            )

    # --------------------------------------------------
    # 5. CALCULATE CLASS DISTRIBUTION
    # --------------------------------------------------

    # Exclude class 0 from the percentage denominator.
    valid = prediction != 0
    valid_count = int(valid.sum())

    print("\nPREDICTED LAND-COVER DISTRIBUTION")
    print("-" * 48)

    if valid_count == 0:
        raise ValueError(
            "The model predicted no valid land-cover pixels."
        )

    for class_id, name in CLASS_NAMES.items():
        count = int(np.count_nonzero(prediction == class_id))

        if class_id == 0:
            continue

        percentage = 100.0 * count / valid_count

        print(
            f"{name:12s}: {count:8,} pixels "
            f"({percentage:6.2f}%)"
        )

    print(f"\nValid classified pixels: {valid_count:,}")
    print(f"Prediction raster: {output_raster}")

    # --------------------------------------------------
    # 6. SAVE COLOUR-CODED MAP
    # --------------------------------------------------

    with timed_stage(
        "unet_prediction",
        "prediction_map_render",
        timings,
    ):
      cmap = ListedColormap(COLORS)

      fig, ax = plt.subplots(figsize=(9, 7))

      ax.imshow(
          prediction,
          cmap=cmap,
          vmin=0,
          vmax=4,
          interpolation="nearest",
      )

      ax.set_title("UrbanGreen AI - Land-Cover Prediction")
      ax.set_xlabel("Pixel column")
      ax.set_ylabel("Pixel row")

      legend_items = [
          Patch(facecolor=COLORS[i], label=CLASS_NAMES[i])
          for i in range(5)
      ]

      ax.legend(handles=legend_items, loc="upper right", fontsize=8)

      fig.tight_layout()
      fig.savefig(output_map, dpi=180, bbox_inches="tight")
      plt.close(fig)

    print(f"Prediction map: {output_map}")
    print("\nPrediction completed.")
    print(
        "Caution: The model was trained on Yelahanka data. "
        "Mysuru results are preliminary and require independent validation."
    )

    return timings


if __name__ == "__main__":
    main()