from pathlib import Path
from contextlib import contextmanager
from datetime import date
import logging
import os
import threading
from urllib.parse import urlsplit

import httpx
import numpy as np
import rasterio
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from backend.geospatial.accessibility import analyse_green_accessibility
from backend.geospatial.park_data import OverpassUnavailableError

from backend.geospatial.satellite_catalog import search_sentinel2
from backend.geospatial.location_pipeline import (
    analyse_location,
    compare_historical_landcover,
    safe_location_name,
)
from backend.geospatial.landsat_thermal import analyse_urban_heat
from backend.geospatial.flood_susceptibility import (
    generate_flood_susceptibility
)

from fastapi.responses import FileResponse
from dotenv import load_dotenv
from backend.timing import timed_stage

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")
_SATELLITE_ANALYSIS_LOCK = threading.Lock()
ANALYSIS_RETRY_AFTER_SECONDS = 30

DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:5174",
)


def get_cors_origins() -> list[str]:
    configured_origins = os.getenv("URBANGREEN_CORS_ORIGINS", "").strip()
    if not configured_origins:
        return list(DEFAULT_CORS_ORIGINS)

    origins = []
    for configured_origin in configured_origins.split(","):
        origin = configured_origin.strip().rstrip("/")
        if not origin:
            continue

        parsed_origin = urlsplit(origin)
        if (
            "*" in origin
            or parsed_origin.scheme not in {"http", "https"}
            or not parsed_origin.netloc
            or parsed_origin.path
            or parsed_origin.query
            or parsed_origin.fragment
            or parsed_origin.username
            or parsed_origin.password
        ):
            raise RuntimeError(
                "URBANGREEN_CORS_ORIGINS must contain comma-separated "
                "exact HTTP(S) origins without paths or wildcards."
            )
        origins.append(origin)

    if not origins:
        raise RuntimeError(
            "URBANGREEN_CORS_ORIGINS must contain at least one origin."
        )

    return list(dict.fromkeys(origins))


@contextmanager
def satellite_analysis_slot():
    """Limit this worker to one expensive satellite analysis at a time."""
    if not _SATELLITE_ANALYSIS_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail=(
                "Another satellite analysis is already running. "
                "Please retry shortly."
            ),
            headers={"Retry-After": str(ANALYSIS_RETRY_AFTER_SECONDS)},
        )

    try:
        yield
    finally:
        _SATELLITE_ANALYSIS_LOCK.release()


FLOOD_LANDCOVER_FILE = (
    PROJECT_ROOT
    / "data"
    / "satellite"
    / "processed"
    / "locations"
    / "Yelahanka"
    / "ccb2ddb0-5faa-4fae-8091-26738dbda2ac"
    / "landcover_prediction.tif"
)

FLOOD_DEM_FILE = (
    PROJECT_ROOT
    / "data"
    / "satellite"
    / "raw"
    / "dem"
    / "yelahanka_dem.tif"
)

FLOOD_OUTPUT_DIR = (
    PROJECT_ROOT
    / "data"
    / "satellite"
    / "processed"
    / "flood_susceptibility"
    / "Yelahanka"
)
PREDICTION_FILE = (
    PROJECT_ROOT
    / "data"
    / "satellite"
    / "processed"
    / "yelahanka_landcover_prediction_4band.tif"
)

MYSURU_DIR = (
    PROJECT_ROOT
    / "data"
    / "satellite"
    / "processed"
    / "locations"
    / "Mysuru_Karnataka"
    / "d72f7b21-be44-474f-a696-7d61fa5666e4"
)

MYSURU_NDVI_FILE = MYSURU_DIR / "mysuru_ndvi.tif"
MYSURU_PREDICTION_FILE = MYSURU_DIR / "landcover_prediction.tif"
MYSURU_NDVI_MAP = MYSURU_DIR / "mysuru_ndvi.png"
MYSURU_LANDCOVER_MAP = MYSURU_DIR / "landcover_prediction.png"


LAND_COVER_CLASSES = {
    1: {"name": "vegetation", "label": "Vegetation"},
    2: {"name": "built_up", "label": "Built-up"},
    3: {"name": "water", "label": "Water"},
    4: {"name": "bare_land", "label": "Bare land"},
}


app = FastAPI(
    title="UrbanGreen AI",
    description=(
        "Deep-learning-powered urban green-space "
        "analysis and planning intelligence."
    ),
    version="0.3.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

URBAN_HEAT_DIR = (
    PROJECT_ROOT
    / "data"
    / "satellite"
    / "processed"
    / "urban_heat"
)

app.mount(
    "/static/urban_heat",
    StaticFiles(directory=str(URBAN_HEAT_DIR)),
    name="urban_heat"
)

@app.get("/api/v1/urban-heat")
def get_urban_heat(
    city_name: str = Query(..., min_length=2, max_length=100),
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    start_date: date = Query(date(2025, 1, 1)),
    end_date: date = Query(date(2025, 3, 31)),
    max_cloud_cover: int = Query(30, ge=0, le=100),
):
    if start_date > end_date:
        raise HTTPException(
            status_code=400,
            detail="Start date must not be after end date.",
        )

    with satellite_analysis_slot():
        return _get_urban_heat_result(
            city_name=city_name,
            latitude=latitude,
            longitude=longitude,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            max_cloud_cover=max_cloud_cover,
        )


def _get_urban_heat_result(
    city_name: str,
    latitude: float,
    longitude: float,
    start_date: str,
    end_date: str,
    max_cloud_cover: int,
):
    try:
        result = analyse_urban_heat(
            city_name=city_name,
            latitude=latitude,
            longitude=longitude,
            start_date=start_date,
            end_date=end_date,
            max_cloud_cover=max_cloud_cover
        )

        temperature_map_path = Path(
          result["temperature_map"]
        ).resolve()

        urban_heat_dir = URBAN_HEAT_DIR.resolve()

        try:
            map_relative_path = temperature_map_path.relative_to(
                urban_heat_dir
            )
        except ValueError as error:
            logger.error("Urban heat output path is outside its data directory.")
            raise RuntimeError("Invalid urban heat output path.") from error

        result["temperature_map_url"] = (
            "/static/urban_heat/"
            + map_relative_path.as_posix()
        )

        return result

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

    except Exception as error:
        logger.error(
            "Urban heat analysis failed; error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Urban heat analysis failed.",
        ) from error

@app.get("/")
def home():
    return {
        "project": "UrbanGreen AI",
        "status": "running",
        "message": "Urban planning intelligence API is ready.",
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "deep_learning_model": "trained",
        "model": "four_band_unet",
        "satellite_pipeline": "partially_connected",
    }


@app.get("/api/v1")
def api_information():
    return {
        "name": "UrbanGreen AI",
        "capabilities": [
            "Satellite imagery analysis",
            "Deep-learning land-cover segmentation",
            "Green-space assessment",
            "Urban planning recommendations",
            "Historical land-cover analysis",
        ],
        "implementation_status": "development",
    }


def read_landcover_stats(prediction_file: Path):
    if not prediction_file.exists():
        raise HTTPException(
            status_code=503,
            detail="The land-cover prediction raster is unavailable.",
        )

    try:
        with rasterio.open(prediction_file) as src:
            prediction = src.read(1)
    except rasterio.errors.RasterioError as error:
        raise HTTPException(
            status_code=500,
            detail="Could not read the prediction raster.",
        ) from error

    valid_pixels = np.isin(
        prediction,
        list(LAND_COVER_CLASSES.keys()),
    )

    total = int(valid_pixels.sum())

    if total == 0:
        raise HTTPException(
            status_code=500,
            detail="No valid land-cover predictions were found.",
        )

    classes = {}

    for class_id, info in LAND_COVER_CLASSES.items():
        count = int(np.count_nonzero(prediction == class_id))

        classes[info["name"]] = {
            "label": info["label"],
            "pixels": count,
            "percentage": round(count / total * 100, 2),
        }

    return {
        "total_valid_pixels": total,
        "land_cover": classes,
    }


@app.get("/api/v1/landcover/stats")
def landcover_statistics():
    stats = read_landcover_stats(PREDICTION_FILE)

    return {
        "study_area": "Yelahanka, Bengaluru",
        "model": "Four-band U-Net",
        "status": "preliminary",
        "independently_validated": False,
        **stats,
    }


@app.get("/api/v1/locations/Mysuru_Karnataka/analysis")
def mysuru_analysis():
    """Return precomputed NDVI and land-cover analysis for Mysuru."""

    for path in [
        MYSURU_NDVI_FILE,
        MYSURU_PREDICTION_FILE,
        MYSURU_NDVI_MAP,
        MYSURU_LANDCOVER_MAP,
    ]:
        if not path.exists():
            raise HTTPException(
                status_code=503,
                detail=f"Required analysis output is missing: {path.name}",
            )

    try:
        with rasterio.open(MYSURU_NDVI_FILE) as src:
            ndvi = src.read(1).astype(np.float32)
            nodata = src.nodata

        if nodata is not None:
            valid_ndvi = ndvi[ndvi != nodata]
        else:
            valid_ndvi = ndvi[np.isfinite(ndvi)]

        valid_ndvi = valid_ndvi[np.isfinite(valid_ndvi)]

        if valid_ndvi.size == 0:
            raise HTTPException(
                status_code=500,
                detail="No valid NDVI pixels were found.",
            )

        stats = read_landcover_stats(MYSURU_PREDICTION_FILE)

    except rasterio.errors.RasterioError as error:
        raise HTTPException(
            status_code=500,
            detail="Could not read Mysuru analysis files.",
        ) from error

    return {
        "study_area": "Mysuru, Karnataka",
        "model": "Four-band U-Net",
        "status": "preliminary",
        "independently_validated": False,
        "ndvi": {
            "mean": round(float(valid_ndvi.mean()), 4),
            "minimum": round(float(valid_ndvi.min()), 4),
            "maximum": round(float(valid_ndvi.max()), 4),
            "pixels_above_0_30_percentage": round(
                float(np.count_nonzero(valid_ndvi >= 0.30))
                / valid_ndvi.size * 100,
                2,
            ),
        },
        **stats,
        "maps": {
            "ndvi": "/api/v1/locations/Mysuru_Karnataka/maps/ndvi",
            "landcover": "/api/v1/locations/Mysuru_Karnataka/maps/landcover",
        },
    }


@app.get("/api/v1/locations/Mysuru_Karnataka/maps/ndvi")
def mysuru_ndvi_map():
    if not MYSURU_NDVI_MAP.exists():
        raise HTTPException(status_code=404, detail="NDVI map not found.")

    from fastapi.responses import FileResponse

    return FileResponse(
        MYSURU_NDVI_MAP,
        media_type="image/png",
    )


@app.get("/api/v1/locations/Mysuru_Karnataka/maps/landcover")
def mysuru_landcover_map():
    if not MYSURU_LANDCOVER_MAP.exists():
        raise HTTPException(
            status_code=404,
            detail="Land-cover map not found.",
        )

    from fastapi.responses import FileResponse

    return FileResponse(
        MYSURU_LANDCOVER_MAP,
        media_type="image/png",
    )

@app.post("/api/v1/locations/analyse")
async def analyse_location_endpoint(
    location: str = Query(..., min_length=2, max_length=80),
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    radius_km: float = Query(2.0, gt=0, le=10),
    max_cloud_cover: float = Query(20.0, ge=0, le=100),
):
    """
    Download and analyse satellite imagery for a location.

    This operation may take several minutes.
    """

    with satellite_analysis_slot():
        try:
            with timed_stage("location_analysis", "api_request"):
                return await analyse_location(
                    location=location,
                    latitude=latitude,
                    longitude=longitude,
                    radius_km=radius_km,
                    max_cloud_cover=max_cloud_cover,
                )

        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=str(error),
            ) from error

        except FileNotFoundError as error:
            raise HTTPException(
                status_code=404,
                detail="Required analysis input or output is unavailable.",
            ) from error

        except httpx.HTTPError as error:
            logger.warning(
                "Satellite data request failed; error_type=%s",
                type(error).__name__,
            )
            raise HTTPException(
                status_code=502,
                detail="Satellite data request failed.",
            ) from error

        except Exception as error:
            logger.error(
                "Location analysis failed; error_type=%s",
                type(error).__name__,
            )
            raise HTTPException(
                status_code=500,
                detail="Location analysis failed.",
            ) from error

def get_location_output(location: str, filename: str) -> Path:
    """Find a generated output for a location."""

    import re

    location = re.sub(
        r"[^a-zA-Z0-9_-]+",
        "_",
        location.strip(),
    ).strip("_")[:80]

    if not location:
        raise HTTPException(
            status_code=400,
            detail="A valid location name is required.",
        )

    locations_dir = (
        PROJECT_ROOT
        / "data"
        / "satellite"
        / "processed"
        / "locations"
    ).resolve()
    base_dir = (locations_dir / location).resolve()

    if not base_dir.is_relative_to(locations_dir):
        raise HTTPException(
            status_code=400,
            detail="A valid location name is required.",
        )

    if not base_dir.exists():
        raise HTTPException(
            status_code=404,
            detail="No processed data exists for this location.",
        )

    # Search product folders, newest first.
    product_dirs = sorted(
        [p for p in base_dir.iterdir() if p.is_dir()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    for product_dir in product_dirs:
        resolved_product_dir = product_dir.resolve()
        if not resolved_product_dir.is_relative_to(base_dir):
            continue

        candidate = (resolved_product_dir / filename).resolve()

        if (
            candidate.is_relative_to(resolved_product_dir)
            and candidate.is_file()
        ):
            return candidate

    raise HTTPException(
        status_code=404,
        detail=f"Map not found: {filename}",
    )


@app.get("/api/v1/locations/maps/ndvi")
def location_ndvi_map(
    location: str = Query(..., min_length=2, max_length=80),
):
    path = get_location_output(
        location,
        f"{safe_location_name(location).lower()}_ndvi.png",
    )

    return FileResponse(path, media_type="image/png")


@app.get("/api/v1/locations/maps/landcover")
def location_landcover_map(
    location: str = Query(..., min_length=2, max_length=80),
):
    path = get_location_output(
        location,
        "landcover_prediction.png",
    )

    return FileResponse(path, media_type="image/png")

@app.get("/api/v1/satellite/search")
async def satellite_search(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    radius_km: float = Query(2.0, gt=0, le=50),
    max_cloud_cover: float = Query(20.0, ge=0, le=100),
    limit: int = Query(5, ge=1, le=20),
):
    try:
        return await search_sentinel2(
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            max_cloud_cover=max_cloud_cover,
            limit=limit,
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    except httpx.HTTPError as error:
        logger.warning(
            "Satellite catalogue request failed; error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="Satellite catalogue request failed.",
        ) from error

@app.get("/api/v1/geocode")
async def geocode_city(
    city: str = Query(..., min_length=2, max_length=100),
):
    """
    Convert a city name into geographic coordinates.
    """

    url = "https://nominatim.openstreetmap.org/search"

    headers = {
        "User-Agent": "UrbanGreenAI/1.0 (urban planning research prototype)"
    }

    params = {
        "q": city,
        "format": "jsonv2",
        "limit": 1,
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            with timed_stage("explore_area", "geocoding_request"):
                response = await client.get(
                    url,
                    params=params,
                    headers=headers,
                )
                response.raise_for_status()
                results = response.json()

    except httpx.HTTPError as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to contact the city geocoding service.",
        ) from error

    if not results:
        raise HTTPException(
            status_code=404,
            detail=f"No matching location found for '{city}'.",
        )

    result = results[0]

    return {
        "search_query": city,
        "display_name": result["display_name"],
        "latitude": float(result["lat"]),
        "longitude": float(result["lon"]),
        "source": "OpenStreetMap Nominatim",
    }

@app.post("/api/v1/locations/change-detection")
async def historical_change_detection_endpoint(
    location: str = Query(..., min_length=2, max_length=80),
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),

    older_start_date: date = Query(date(2023, 1, 1)),
    older_end_date: date = Query(date(2023, 3, 31)),

    newer_start_date: date = Query(date(2026, 1, 1)),
    newer_end_date: date = Query(date(2026, 3, 31)),

    radius_km: float = Query(2.0, gt=0, le=10),
    max_cloud_cover: float = Query(20.0, ge=0, le=100),
):
    if older_start_date > older_end_date or newer_start_date > newer_end_date:
        raise HTTPException(
            status_code=400,
            detail="Each start date must not be after its end date.",
        )

    with satellite_analysis_slot():
        try:
            return await compare_historical_landcover(
                location=location,
                latitude=latitude,
                longitude=longitude,
                older_start_date=older_start_date.isoformat(),
                older_end_date=older_end_date.isoformat(),
                newer_start_date=newer_start_date.isoformat(),
                newer_end_date=newer_end_date.isoformat(),
                radius_km=radius_km,
                max_cloud_cover=max_cloud_cover,
            )

        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=str(error),
            ) from error

        except FileNotFoundError as error:
            raise HTTPException(
                status_code=404,
                detail="Required historical analysis input or output is unavailable.",
            ) from error

@app.get("/api/v1/locations/change-detection/maps/{map_type}")
def get_change_detection_map(
    map_type: str,
    location: str = Query(...),
):
    map_files = {
        "older_landcover": "older_landcover.png",
        "newer_landcover": "newer_landcover.png",
        "transition": "landcover_transition.png",
    }

    if map_type not in map_files:
        raise HTTPException(
            status_code=400,
            detail="Invalid map type.",
        )

    location_folder = safe_location_name(location)

    map_path = (
        PROJECT_ROOT
        / "data"
        / "satellite"
        / "processed"
        / "locations"
        / location_folder
        / "change_detection"
        / map_files[map_type]
    )

    if not map_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Map not found. Run historical comparison first.",
        )

    return FileResponse(
        map_path,
        media_type="image/png",
    )

@app.get("/api/v1/green-accessibility")
def get_green_accessibility(
    city_name: str = Query(..., min_length=2, max_length=100),
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    distance: int = Query(3000, ge=100, le=10000),
):
    try:
        total_timings = {}
        with timed_stage(
            "explore_area",
            "green_accessibility_total",
            total_timings,
        ):
            result = analyse_green_accessibility(
                latitude=latitude,
                longitude=longitude,
                distance=distance
            )

        result["timings_seconds"]["total"] = total_timings[
            "green_accessibility_total"
        ]
        return {
            "city": city_name,
            "statistics": result["statistics"],
            "timings_seconds": result["timings_seconds"],
            "data_sources": result.get("data_sources"),
            "message": "Green-space accessibility analysis completed successfully."
        }

    except OverpassUnavailableError as error:
        logger.warning(
            "Green-space accessibility unavailable; error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=(
                "Green-space accessibility is temporarily unavailable. "
                "Satellite, NDVI, and land-cover results are unaffected; "
                "please retry accessibility analysis."
            ),
        ) from error

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

    except Exception as error:
        logger.error(
            "Green-space accessibility failed; error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Green-space accessibility analysis failed.",
        ) from error

@app.get("/api/v1/flood-susceptibility")
def get_flood_susceptibility():

    if not FLOOD_LANDCOVER_FILE.exists():
        raise HTTPException(
            status_code=404,
            detail="Yelahanka land-cover raster not found."
        )

    if not FLOOD_DEM_FILE.exists():
        raise HTTPException(
            status_code=404,
            detail="Yelahanka DEM file not found."
        )

    try:
        result = generate_flood_susceptibility(
            landcover_path=FLOOD_LANDCOVER_FILE,
            dem_path=FLOOD_DEM_FILE,
            output_dir=FLOOD_OUTPUT_DIR
        )

        return {
            "study_area": "Yelahanka, Bengaluru",
            "status": "preliminary",
            "independently_validated": False,
            "total_land_pixels": result["total_pixels"],
            "average_susceptibility": result[
                "average_susceptibility"
            ],
            "zones": result["zones"],
            "map_url": "/api/v1/flood-susceptibility/map"
        }

    except Exception as error:
        logger.error(
            "Flood susceptibility analysis failed; error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Flood susceptibility analysis failed.",
        ) from error


@app.get("/api/v1/flood-susceptibility/map")
def get_flood_susceptibility_map():

    map_path = FLOOD_OUTPUT_DIR / "flood_susceptibility.png"

    if not map_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Flood susceptibility map not found. Run the analysis first."
        )

    return FileResponse(
        map_path,
        media_type="image/png"
    )