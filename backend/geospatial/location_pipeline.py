import asyncio
import json
import logging
import re
import subprocess
import shutil
import sys
from pathlib import Path
from time import perf_counter
from uuid import uuid4
import numpy as np
import rasterio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from matplotlib.colors import ListedColormap
from matplotlib.patches import Patch

from rasterio.warp import reproject, Resampling
from backend.geospatial.satellite_catalog import search_sentinel2
from backend.cdse_download import download_product_bands
from backend.ml.predict_landcover import main as predict_landcover
from backend.timing import timed_stage

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CROP_CACHE_SCHEMA_VERSION = 1
_ANALYSIS_LOCKS: dict[str, asyncio.Lock] = {}
logger = logging.getLogger(__name__)


def safe_location_name(name: str) -> str:
    """Create a safe folder name for the requested location."""

    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip())
    cleaned = cleaned.strip("_")

    if not cleaned:
        raise ValueError("Please provide a valid location name.")

    return cleaned[:80]


def _source_band_signatures(product_dir: Path) -> dict | None:
    signatures = {}
    for band in ("B02", "B03", "B04", "B08"):
        band_path = next(
            product_dir.glob(f"*_{band}_10m.jp2"),
            None,
        )
        if band_path is None or not band_path.is_file():
            return None

        try:
            stat = band_path.stat()
        except OSError:
            return None

        if stat.st_size == 0:
            return None

        signatures[band] = {
            "filename": band_path.name,
            "size_bytes": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        }

    return signatures


def _crop_cache_matches(
    image_path: Path,
    product_dir: Path,
    location: str,
    latitude: float,
    longitude: float,
    radius_km: float,
) -> bool:
    manifest_path = image_path.with_suffix(".cache.json")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False

    if not isinstance(manifest, dict):
        return False

    if (
        manifest.get("schema_version") != CROP_CACHE_SCHEMA_VERSION
        or manifest.get("location") != location
        or manifest.get("product_id") != product_dir.name
        or manifest.get("latitude") != latitude
        or manifest.get("longitude") != longitude
        or manifest.get("radius_km") != radius_km
        or manifest.get("source_bands")
        != _source_band_signatures(product_dir)
    ):
        return False

    try:
        if image_path.stat().st_size == 0:
            return False
        with rasterio.open(image_path) as source:
            return (
                source.count == 4
                and source.width > 0
                and source.height > 0
            )
    except (OSError, ValueError, rasterio.errors.RasterioError):
        return False


def _write_crop_cache_manifest(
    image_path: Path,
    product_dir: Path,
    location: str,
    latitude: float,
    longitude: float,
    radius_km: float,
) -> None:
    source_bands = _source_band_signatures(product_dir)
    if source_bands is None:
        raise FileNotFoundError(
            f"Required source bands are missing from {product_dir}."
        )

    manifest = {
        "schema_version": CROP_CACHE_SCHEMA_VERSION,
        "location": location,
        "product_id": product_dir.name,
        "latitude": latitude,
        "longitude": longitude,
        "radius_km": radius_km,
        "source_bands": source_bands,
    }

    manifest_path = image_path.with_suffix(".cache.json")
    temporary_path = manifest_path.with_name(
        f"{manifest_path.name}.{uuid4().hex}.tmp"
    )
    try:
        temporary_path.write_text(
            json.dumps(manifest, sort_keys=True),
            encoding="utf-8",
        )
        temporary_path.replace(manifest_path)
    finally:
        temporary_path.unlink(missing_ok=True)


async def analyse_location(
    location: str,
    latitude: float,
    longitude: float,
    radius_km: float = 2.0,
    max_cloud_cover: float = 20.0,
    start_date: str | None = None,
    end_date: str | None = None,
):
    location_key = safe_location_name(location)
    lock = _ANALYSIS_LOCKS.setdefault(
        location_key,
        asyncio.Lock(),
    )
    async with lock:
        return await _analyse_location_unlocked(
            location=location_key,
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            max_cloud_cover=max_cloud_cover,
            start_date=start_date,
            end_date=end_date,
        )


async def _analyse_location_unlocked(
    location: str,
    latitude: float,
    longitude: float,
    radius_km: float = 2.0,
    max_cloud_cover: float = 20.0,
    start_date: str | None = None,
    end_date: str | None = None,
):
    """
    Download and analyse Sentinel-2 imagery for a location.

    Returns paths to the generated maps and analysis outputs.
    """

    location = safe_location_name(location)
    analysis_started = perf_counter()
    timings = {}

    # 1. Search for satellite imagery.
    with timed_stage(
        "location_analysis",
        "sentinel_catalogue_search",
        timings,
    ):
        catalogue = await search_sentinel2(
         latitude=latitude,
         longitude=longitude,
         radius_km=radius_km,
         start_date=start_date,
         end_date=end_date,
         max_cloud_cover=max_cloud_cover,
         limit=5,
        )

    products = catalogue.get("results", [])

    if not products:
        raise ValueError(
            "No suitable Sentinel-2 imagery was found. "
            "Try a different date range or cloud-cover limit."
        )

    # 2. Select the most recent matching product.
    selected_product = products[0]
    product_id = selected_product.get("product_id")

    if not product_id:
        raise ValueError(
            "The satellite catalogue did not return a product ID."
        )

    # 3. Download the four required satellite bands.
    with timed_stage(
        "location_analysis",
        "satellite_band_acquisition",
        timings,
    ):
        product_dir = await download_product_bands(
            product_id=product_id,
            location=location,
            bands=("B02", "B03", "B04", "B08"),
        )

    # 4. Crop the image around the requested coordinates.
    # Use the existing cropping module as a subprocess so its
    # command-line interface and output messages remain available.
    crop_command = [
      sys.executable,
      "-m",
      "backend.geospatial.crop_location_bands",
      "--location",
      location,
      "--latitude",
      str(latitude),
      "--longitude",
      str(longitude),
      "--radius-km",
      str(radius_km),
      "--product-name",
      product_dir.name,
    ]

   

    # Find the cropped image generated for this product.
    processed_dir = (
        PROJECT_ROOT
        / "data"
        / "satellite"
        / "processed"
        / "locations"
        / location
        / product_dir.name
    )

    image_path = processed_dir / f"{location.lower()}_4band_10m.tif"
    crop_log = "Using cached cropped image."
    crop_metrics = {"cache_hit": False}
    with timed_stage(
        "location_analysis",
        "crop_satellite_image",
        timings,
        crop_metrics,
    ):
        if _crop_cache_matches(
            image_path,
            product_dir,
            location,
            latitude,
            longitude,
            radius_km,
        ):
            crop_metrics["cache_hit"] = True
            print(f"Using validated cached cropped image: {image_path}")
        else:
            crop_result = await asyncio.to_thread(
                subprocess.run,
                crop_command,
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            crop_log = crop_result.stdout

            if not image_path.exists():
                raise FileNotFoundError(
                    f"Cropped image was not created: {image_path}"
                )

            try:
                _write_crop_cache_manifest(
                    image_path,
                    product_dir,
                    location,
                    latitude,
                    longitude,
                    radius_km,
                )
            except OSError as error:
                logger.warning(
                    "Could not save crop cache manifest: %s",
                    type(error).__name__,
                )

    if not image_path.exists():
        raise FileNotFoundError(
            f"Cropped image was not created: {image_path}"
        )

    # 5. Calculate NDVI.
    with timed_stage("location_analysis", "ndvi_processing", timings):
        ndvi_result = await asyncio.to_thread(
            subprocess.run,
            [
                sys.executable,
                "-m",
                "backend.geospatial.calculate_location_ndvi",
                "--input",
                str(image_path),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )

    # 6. Predict land cover.
    with timed_stage("location_analysis", "unet_prediction", timings):
        prediction_timings = await asyncio.to_thread(
         predict_landcover,
         input_path=str(image_path),
         output_dir=str(processed_dir),
        )
        timings.update({
            f"unet_{stage}": elapsed
            for stage, elapsed in prediction_timings.items()
        })

    prediction_log = "Land-cover prediction completed."

    # 7. Read NDVI and land-cover rasters to calculate statistics.
    ndvi_path = processed_dir / f"{location.lower()}_ndvi.tif"
    landcover_path = processed_dir / "landcover_prediction.tif"

    if not ndvi_path.exists():
        raise FileNotFoundError(
            f"NDVI raster was not created: {ndvi_path}"
        )

    if not landcover_path.exists():
        raise FileNotFoundError(
            f"Land-cover raster was not created: {landcover_path}"
        )

    class_definitions = {
        1: ("vegetation", "Vegetation"),
        2: ("built_up", "Built-up"),
        3: ("water", "Water"),
        4: ("bare_land", "Bare land"),
    }

    with timed_stage("location_analysis", "statistics_and_outputs", timings):
        with rasterio.open(ndvi_path) as src:
            ndvi_values = src.read(1).astype(np.float32)
            ndvi_nodata = src.nodata

        valid_ndvi = np.isfinite(ndvi_values)

        if ndvi_nodata is not None:
            valid_ndvi &= ndvi_values != ndvi_nodata

        ndvi_values = ndvi_values[valid_ndvi]

        if ndvi_values.size == 0:
            raise ValueError("No valid NDVI pixels were found.")

        ndvi_stats = {
            "mean": round(float(ndvi_values.mean()), 4),
            "minimum": round(float(ndvi_values.min()), 4),
            "maximum": round(float(ndvi_values.max()), 4),
            "pixels_above_0_30_percentage": round(
                float(np.mean(ndvi_values >= 0.30) * 100),
                2,
            ),
        }

        with rasterio.open(landcover_path) as src:
            prediction = src.read(1)

        valid_prediction = np.isin(
            prediction,
            list(class_definitions.keys()),
        )

        total_valid_pixels = int(valid_prediction.sum())

        if total_valid_pixels == 0:
            raise ValueError("No valid land-cover predictions were found.")

        land_cover = {}

        for class_id, (key, label) in class_definitions.items():
            pixel_count = int(np.count_nonzero(prediction == class_id))

            land_cover[key] = {
                "label": label,
                "pixels": pixel_count,
                "percentage": round(
                    pixel_count / total_valid_pixels * 100,
                    2,
                ),
            }

    timings["total"] = round(perf_counter() - analysis_started, 3)
    logger.info(
        "stage_timing operation=location_analysis stage=total "
        "elapsed_seconds=%.3f outcome=success",
        timings["total"],
    )

    # 8. Return the metadata, statistics, and output paths.
    return {
        "study_area": location,
        "coordinates": {
            "latitude": latitude,
            "longitude": longitude,
        },
        "radius_km": radius_km,
        "satellite_product": product_id,
        "acquisition_datetime": selected_product.get(
            "acquisition_datetime"
        ),
        "cloud_cover_percent": selected_product.get(
            "cloud_cover_percent"
        ),
        "status": "preliminary",
        "independently_validated": False,
        "timings_seconds": timings,
        "ndvi": ndvi_stats,
        "total_valid_pixels": total_valid_pixels,
        "land_cover": land_cover,
        "outputs": {
            "processed_image": str(image_path),
            "ndvi_map": str(
                processed_dir / f"{location.lower()}_ndvi.png"
            ),
            "ndvi_raster": str(ndvi_path),
            "landcover_map": str(
                processed_dir / "landcover_prediction.png"
            ),
            "landcover_raster": str(landcover_path),
        },
        "processing_logs": {
            "cropping": crop_log,
            "ndvi": ndvi_result.stdout,
            "landcover": prediction_log,
        },
    }

async def compare_historical_landcover(
    location: str,
    latitude: float,
    longitude: float,
    older_start_date: str,
    older_end_date: str,
    newer_start_date: str,
    newer_end_date: str,
    radius_km: float = 2.0,
    max_cloud_cover: float = 20.0,
):
    """
    Compare land-cover predictions from two different periods.
    """

    # 1. Analyse the older satellite image.
    older_result = await analyse_location(
        location=location,
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        max_cloud_cover=max_cloud_cover,
        start_date=older_start_date,
        end_date=older_end_date,
    )

    # 2. Analyse the newer satellite image.
    newer_result = await analyse_location(
        location=location,
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        max_cloud_cover=max_cloud_cover,
        start_date=newer_start_date,
        end_date=newer_end_date,
    )

    older_path = Path(older_result["outputs"]["landcover_raster"])
    newer_path = Path(newer_result["outputs"]["landcover_raster"])

    # 3. Read both land-cover prediction rasters.
    with rasterio.open(older_path) as older_src:

        older_data = older_src.read(1)

        reference_transform = older_src.transform
        reference_crs = older_src.crs
        reference_profile = older_src.profile.copy()

        # 4. Align the newer raster with the older raster.
        with rasterio.open(newer_path) as newer_src:

            newer_aligned = np.zeros(
                older_data.shape,
                dtype=np.uint8,
            )

            reproject(
                source=rasterio.band(newer_src, 1),
                destination=newer_aligned,
                src_transform=newer_src.transform,
                src_crs=newer_src.crs,
                dst_transform=reference_transform,
                dst_crs=reference_crs,
                src_nodata=newer_src.nodata,
                dst_nodata=0,
                resampling=Resampling.nearest,
            )

    # 5. Identify valid pixels.
    class_ids = [1, 2, 3, 4]

    valid_pixels = (
        np.isin(older_data, class_ids)
        & np.isin(newer_aligned, class_ids)
    )

    total_pixels = int(valid_pixels.sum())

    if total_pixels == 0:
        raise ValueError(
            "No overlapping valid pixels were found "
            "between the two satellite images."
        )

    # 6. Encode transitions.
    # Example: 12 means vegetation changed to built-up.
    transition = np.zeros(
        older_data.shape,
        dtype=np.uint8,
    )

    transition[valid_pixels] = (
        older_data[valid_pixels] * 10
        + newer_aligned[valid_pixels]
    )

    # 7. Calculate land-cover changes.
    class_definitions = {
        1: ("vegetation", "Vegetation"),
        2: ("built_up", "Built-up"),
        3: ("water", "Water"),
        4: ("bare_land", "Bare land"),
    }

    changes = {}

    for class_id, (key, label) in class_definitions.items():

        older_count = int(
            np.count_nonzero(
                (older_data == class_id) & valid_pixels
            )
        )

        newer_count = int(
            np.count_nonzero(
                (newer_aligned == class_id) & valid_pixels
            )
        )

        older_percentage = older_count / total_pixels * 100
        newer_percentage = newer_count / total_pixels * 100

        changes[key] = {
            "label": label,
            "older_percentage": round(older_percentage, 2),
            "newer_percentage": round(newer_percentage, 2),
            "change_percentage_points": round(
                newer_percentage - older_percentage,
                2,
            ),
        }

    # 8. Save the transition raster.
    output_dir = (
        PROJECT_ROOT
        / "data"
        / "satellite"
        / "processed"
        / "locations"
        / safe_location_name(location)
        / "change_detection"
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path = output_dir / "landcover_transition.tif"

    reference_profile.update(
        driver="GTiff",
        count=1,
        dtype="uint8",
        nodata=0,
        compress="lzw",
    )

    with rasterio.open(
        output_path,
        "w",
        **reference_profile,
    ) as destination:

        destination.write(
            transition,
            1,
        )
        # 9. Save the older and newer land-cover maps.
    older_map_path = output_dir / "older_landcover.png"
    newer_map_path = output_dir / "newer_landcover.png"

    shutil.copy2(
        older_result["outputs"]["landcover_map"],
        older_map_path,
    )

    shutil.copy2(
        newer_result["outputs"]["landcover_map"],
        newer_map_path,
    )

    # 10. Generate a visual transition map.
    changed_pixels = (
        (older_data != newer_aligned) & valid_pixels
    )

    transition_visual = np.zeros(
        older_data.shape,
        dtype=np.uint8,
    )

    transition_visual[changed_pixels] = 1

    transition_cmap = ListedColormap([
        "#bdbdbd",
        "#e67e22",
    ])

    fig, ax = plt.subplots(figsize=(9, 7))

    ax.imshow(
        transition_visual,
        cmap=transition_cmap,
        vmin=0,
        vmax=1,
    )

    legend_items = [
        Patch(
            facecolor="#bdbdbd",
            label="No detected change",
        ),
        Patch(
            facecolor="#e67e22",
            label="Detected change",
        ),
    ]

    ax.legend(
        handles=legend_items,
        loc="lower right",
    )

    ax.set_title("Historical Land-Cover Change")
    ax.axis("off")

    fig.tight_layout()

    transition_map_path = output_dir / "landcover_transition.png"

    fig.savefig(
        transition_map_path,
        dpi=180,
        bbox_inches="tight",
    )

    plt.close(fig)
        # 9. Return the comparison results.
    return {
        "study_area": location,
        "older_observation": {
            "start_date": older_start_date,
            "end_date": older_end_date,
            "satellite_product": older_result["satellite_product"],
        },
        "newer_observation": {
            "start_date": newer_start_date,
            "end_date": newer_end_date,
            "satellite_product": newer_result["satellite_product"],
        },
        "total_compared_pixels": total_pixels,
        "land_cover_changes": changes,
        "maps": {
    "older_landcover": str(older_map_path),
    "newer_landcover": str(newer_map_path),
    "transition": str(transition_map_path),
},
        "status": "preliminary",
        "independently_validated": False,
    }