import argparse
import asyncio
import json
import logging
import random
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx
import rasterio

from backend.cdse_auth import get_access_token
from backend.timing import timed_stage


# ============================================================
# CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DOWNLOAD_ROOT = (
    PROJECT_ROOT
    / "data"
    / "satellite"
    / "locations"
)

ODATA_ROOT = (
    "https://catalogue.dataspace.copernicus.eu/odata/v1"
)

DOWNLOAD_ROOT_URL = (
    "https://download.dataspace.copernicus.eu/odata/v1"
)

REQUIRED_BANDS = ("B02", "B03", "B04", "B08")
BAND_CACHE_MANIFEST = ".urbangreen-band-cache.json"
BAND_CACHE_SCHEMA_VERSION = 1
MAX_REQUEST_ATTEMPTS = 2
MAX_RETRY_AFTER_SECONDS = 30
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
logger = logging.getLogger("urbangreen.download")


def _retry_after_seconds(value: str | None) -> float | None:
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


async def _wait_before_retry(
    error: Exception,
    attempt: int,
    operation: str,
) -> bool:
    if attempt + 1 >= MAX_REQUEST_ATTEMPTS:
        return False

    retry_after = None
    status_code = None
    if isinstance(error, httpx.HTTPStatusError):
        status_code = error.response.status_code
        if status_code not in RETRYABLE_STATUS_CODES:
            return False
        retry_after = _retry_after_seconds(
            error.response.headers.get("Retry-After")
        )
        if (
            retry_after is not None
            and retry_after > MAX_RETRY_AFTER_SECONDS
        ):
            logger.warning(
                "CDSE retry skipped: operation=%s status=%s "
                "reason=retry_after_exceeds_wait_limit",
                operation,
                status_code,
            )
            return False
    elif not isinstance(
        error,
        (httpx.TimeoutException, httpx.NetworkError),
    ):
        return False

    base_delay = min(2.0, 0.5 * (2**attempt))
    delay = random.uniform(base_delay * 0.75, base_delay * 1.25)
    if retry_after is not None:
        delay = max(delay, retry_after)

    logger.warning(
        "CDSE transient request failure; retrying: operation=%s "
        "attempt=%s status=%s error_type=%s",
        operation,
        attempt + 1,
        status_code,
        type(error).__name__,
    )
    await asyncio.sleep(delay)
    return True


# ============================================================
# LOCATION UTILITIES
# ============================================================

def safe_location_name(name: str) -> str:
    """Convert a location name into a safe folder name."""

    cleaned = re.sub(
        r"[^a-zA-Z0-9_-]+",
        "_",
        name.strip(),
    )

    cleaned = cleaned.strip("_")

    if not cleaned:
        raise ValueError(
            "Please provide a valid location name."
        )

    return cleaned[:80]


# ============================================================
# COPERNICUS ODATA HELPERS
# ============================================================

async def get_json(
    client: httpx.AsyncClient,
    url: str,
    headers: dict,
) -> dict:
    """Request JSON data from Copernicus."""

    with timed_stage("satellite_band_acquisition", "odata_json_request"):
        for attempt in range(MAX_REQUEST_ATTEMPTS):
            try:
                response = await client.get(
                    url,
                    headers=headers,
                )
                response.raise_for_status()
                return response.json()
            except (
                httpx.HTTPStatusError,
                httpx.TimeoutException,
                httpx.NetworkError,
            ) as error:
                if not await _wait_before_retry(
                    error,
                    attempt,
                    "odata_json_request",
                ):
                    raise
                if isinstance(error, httpx.HTTPStatusError):
                    await error.response.aclose()


async def list_folder(
    client: httpx.AsyncClient,
    url: str,
    headers: dict,
) -> list[dict]:
    """List all immediate entries in a Copernicus folder."""

    results = []
    next_url = url

    while next_url:
        data = await get_json(
            client,
            next_url,
            headers,
        )

        # OData responses use 'value'; some Nodes responses
        # use 'result'.
        entries = data.get(
            "value",
            data.get("result", []),
        )

        results.extend(entries)

        # Follow pagination if the endpoint supplies it.
        next_url = data.get("@odata.nextLink")

    return results


async def find_child(
    client: httpx.AsyncClient,
    parent_url: str,
    child_name: str,
    headers: dict,
) -> dict:
    """Find a named child inside a Copernicus folder."""

    children = await list_folder(
        client,
        parent_url,
        headers,
    )

    child = next(
        (
            item
            for item in children
            if item.get("Name") == child_name
        ),
        None,
    )

    if child is None:
        available = [
            item.get("Name")
            for item in children
        ]

        raise FileNotFoundError(
            f"Could not find {child_name!r}. "
            f"Available entries: {available}"
        )

    return child


def child_nodes_url(
    parent_url: str,
    child_name: str,
) -> str:
    """Build the URL for a named child node."""

    encoded_name = quote(
        child_name,
        safe="",
    )

    return (
        f"{parent_url}"
        f"({encoded_name})/Nodes"
    )


def _is_valid_band(path: Path, band: str) -> bool:
    if not path.name.endswith(f"_{band}_10m.jp2"):
        return False

    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
        with rasterio.open(path) as source:
            return (
                source.count == 1
                and source.width > 0
                and source.height > 0
            )
    except (OSError, ValueError, rasterio.errors.RasterioError):
        return False


def _find_band_file(directory: Path, band: str) -> Path | None:
    return next(
        (
            path
            for path in directory.glob(f"*_{band}_10m.jp2")
            if _is_valid_band(path, band)
        ),
        None,
    )


def _band_manifest_matches(
    directory: Path,
    product_id: str,
    requested_bands: tuple[str, ...],
) -> bool:
    manifest_path = directory / BAND_CACHE_MANIFEST

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False

    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != BAND_CACHE_SCHEMA_VERSION
        or manifest.get("product_id") != product_id
        or manifest.get("odata_id") != directory.name
    ):
        return False

    assets = manifest.get("bands")
    if not isinstance(assets, dict):
        return False

    for band in requested_bands:
        asset = assets.get(band)
        if not isinstance(asset, dict):
            return False

        filename = asset.get("filename")
        if not isinstance(filename, str) or Path(filename).name != filename:
            return False

        band_path = directory / filename
        try:
            stat = band_path.stat()
        except OSError:
            return False

        if (
            stat.st_size != asset.get("size_bytes")
            or stat.st_mtime_ns != asset.get("mtime_ns")
            or not _is_valid_band(band_path, band)
        ):
            return False

    return True


def _find_cached_product(
    location_folder: str,
    product_id: str,
    requested_bands: tuple[str, ...],
) -> Path | None:
    location_dir = DOWNLOAD_ROOT / location_folder
    if not location_dir.is_dir():
        return None

    for product_dir in location_dir.iterdir():
        if (
            product_dir.is_dir()
            and _band_manifest_matches(
                product_dir,
                product_id,
                requested_bands,
            )
        ):
            return product_dir

    return None


def _write_band_manifest(
    directory: Path,
    product_id: str,
    odata_id: str,
    requested_bands: tuple[str, ...],
) -> None:
    assets = {}
    for band in requested_bands:
        band_path = _find_band_file(directory, band)
        if band_path is None:
            raise FileNotFoundError(
                f"A valid {band} asset was not found in {directory}."
            )

        stat = band_path.stat()
        assets[band] = {
            "filename": band_path.name,
            "size_bytes": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        }

    manifest = {
        "schema_version": BAND_CACHE_SCHEMA_VERSION,
        "product_id": product_id,
        "odata_id": odata_id,
        "bands": assets,
    }

    manifest_path = directory / BAND_CACHE_MANIFEST
    temporary_path = directory / (
        f"{BAND_CACHE_MANIFEST}.{uuid4().hex}.tmp"
    )
    try:
        temporary_path.write_text(
            json.dumps(manifest, sort_keys=True),
            encoding="utf-8",
        )
        temporary_path.replace(manifest_path)
    finally:
        temporary_path.unlink(missing_ok=True)


# ============================================================
# DOWNLOAD HELPER
# ============================================================

async def download_file(
    client: httpx.AsyncClient,
    url: str,
    headers: dict,
    destination: Path,
) -> int:
    """Stream a file to disk without loading it all into memory."""

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    for attempt in range(MAX_REQUEST_ATTEMPTS):
        temporary = destination.with_name(
            f"{destination.name}.{uuid4().hex}.part"
        )
        downloaded_bytes = 0

        try:
            async with client.stream(
                "GET",
                url,
                headers=headers,
            ) as response:
                response.raise_for_status()

                with temporary.open("wb") as output:
                    async for chunk in response.aiter_bytes():
                        output.write(chunk)
                        downloaded_bytes += len(chunk)

            temporary.replace(destination)
            return downloaded_bytes
        except (
            httpx.HTTPStatusError,
            httpx.TimeoutException,
            httpx.NetworkError,
        ) as error:
            if not await _wait_before_retry(
                error,
                attempt,
                "band_download",
            ):
                raise
        finally:
            temporary.unlink(missing_ok=True)

    raise RuntimeError("Copernicus band download exhausted its retries.")


# ============================================================
# PRODUCT IDENTIFICATION
# ============================================================

async def resolve_product_uuid(
    client: httpx.AsyncClient,
    product_id: str,
    headers: dict,
) -> str:
    """
    Resolve either an OData UUID or a Sentinel-2 product name
    to the actual Copernicus OData product UUID.
    """

    if re.fullmatch(
        r"[0-9a-fA-F-]{36}",
        product_id,
    ):
        url = (
            f"{ODATA_ROOT}/Products"
            f"({product_id})"
        )

        product = await get_json(
            client,
            url,
            headers,
        )

        return product["Id"]

    product_name = product_id.removesuffix(".SAFE")

    candidates = [
        f"{product_name}.SAFE",
        product_id,
    ]

    for candidate in dict.fromkeys(candidates):
        escaped_name = candidate.replace(
            "'",
            "''",
        )

        filter_value = quote(
            f"Name eq '{escaped_name}'",
            safe="()'=$",
        )

        url = (
            f"{ODATA_ROOT}/Products"
            f"?$filter={filter_value}"
        )

        data = await get_json(
            client,
            url,
            headers,
        )

        products = data.get("value", [])

        if products:
            return products[0]["Id"]

    raise FileNotFoundError(
        f"No OData product matched {product_id!r}. "
        "Check that the product ID or product name "
        "comes from the Copernicus catalogue."
    )


# ============================================================
# SENTINEL-2 BAND DOWNLOAD
# ============================================================

async def download_product_bands(
    product_id: str,
    location: str,
    bands: tuple[str, ...] = REQUIRED_BANDS,
) -> Path:
    """
    Download selected Sentinel-2 10 m bands.

    Output:
    data/satellite/locations/<location>/<product_uuid>/
    """

    requested_bands = tuple(
        dict.fromkeys(bands)
    )

    invalid_bands = (
        set(requested_bands)
        - set(REQUIRED_BANDS)
    )

    if invalid_bands:
        raise ValueError(
            f"Unsupported bands: {sorted(invalid_bands)}. "
            f"Allowed bands: {REQUIRED_BANDS}"
        )

    if not requested_bands:
        raise ValueError(
            "Select at least one satellite band."
        )

    location_folder = safe_location_name(location)

    cache_metrics = {
        "cache_hit": False,
        "band_count": len(requested_bands),
    }
    with timed_stage(
        "satellite_band_acquisition",
        "validated_band_cache_lookup",
        attributes=cache_metrics,
    ):
        cached_product_dir = _find_cached_product(
            location_folder,
            product_id,
            requested_bands,
        )
        if cached_product_dir is not None:
            cache_metrics["cache_hit"] = True
            return cached_product_dir

    with timed_stage("satellite_band_acquisition", "cdse_authentication"):
        token = await get_access_token()

    headers = {
        "Authorization": f"Bearer {token}"
    }

    timeout = httpx.Timeout(
        180.0,
        connect=30.0,
    )

    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
    ) as client:

        with timed_stage(
            "satellite_band_acquisition",
            "product_resolution_and_metadata",
        ):
            # Resolve the catalogue identifier to its OData UUID.
            odata_id = await resolve_product_uuid(
                client,
                product_id,
                headers,
            )

            # Read the actual product name.
            product_url = (
                f"{ODATA_ROOT}/Products"
                f"({odata_id})"
            )

            product = await get_json(
                client,
                product_url,
                headers,
            )

            product_name = product.get(
                "Name",
                odata_id,
            )

        output_dir = (
            DOWNLOAD_ROOT
            / location_folder
            / odata_id
        )

        output_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        # Return immediately if all requested bands are already downloaded.
        cache_metrics = {
            "cache_hit": False,
            "band_count": len(requested_bands),
        }
        with timed_stage(
            "satellite_band_acquisition",
            "cached_band_check",
            attributes=cache_metrics,
        ):
            cached_bands = {
                band: _find_band_file(output_dir, band)
                for band in requested_bands
            }
            all_bands_cached = all(cached_bands.values())
            cache_metrics["cache_hit"] = all_bands_cached
            cache_metrics["validated_band_count"] = sum(
                path is not None for path in cached_bands.values()
            )

        if all_bands_cached:
            print("All requested satellite bands are already cached.")
            _write_band_manifest(
                output_dir,
                product_id,
                odata_id,
                requested_bands,
            )
            return output_dir
        
        print(f"Location: {location}")
        print(f"Product: {product_name}")
        print(f"OData UUID: {odata_id}")
        print(f"Output folder: {output_dir}")

        # ----------------------------------------------------
        # Locate the SAFE product directory.
        # ----------------------------------------------------

        nodes_url = (
            f"{DOWNLOAD_ROOT_URL}/Products"
            f"({odata_id})/Nodes"
        )

        safe_folder = await find_child(
            client,
            nodes_url,
            product_name,
            headers,
        )

        safe_url = child_nodes_url(
            nodes_url,
            safe_folder["Name"],
        )

        # ----------------------------------------------------
        # Locate GRANULE.
        # ----------------------------------------------------

        granule_folder = await find_child(
            client,
            safe_url,
            "GRANULE",
            headers,
        )

        granule_url = child_nodes_url(
            safe_url,
            granule_folder["Name"],
        )

        granules = await list_folder(
            client,
            granule_url,
            headers,
        )

        if not granules:
            raise FileNotFoundError(
                "No granule folders were found "
                "in the selected product."
            )

        # Prefer the granule matching the product tile.
        tile_match = re.search(
            r"_T(\d{2}[A-Z]{3})_",
            product_name,
        )

        tile_id = (
            tile_match.group(1)
            if tile_match
            else None
        )

        selected_granule = next(
            (
                item
                for item in granules
                if (
                    tile_id
                    and tile_id in item.get("Name", "")
                )
            ),
            granules[0],
        )

        image_url = child_nodes_url(
            granule_url,
            selected_granule["Name"],
        )

        # ----------------------------------------------------
        # Locate IMG_DATA/R10m.
        # ----------------------------------------------------

        img_data = await find_child(
            client,
            image_url,
            "IMG_DATA",
            headers,
        )

        img_url = child_nodes_url(
            image_url,
            img_data["Name"],
        )

        resolution_folder = await find_child(
            client,
            img_url,
            "R10m",
            headers,
        )

        resolution_url = child_nodes_url(
            img_url,
            resolution_folder["Name"],
        )

        files = await list_folder(
            client,
            resolution_url,
            headers,
        )

        # ----------------------------------------------------
        # Download the requested bands.
        # ----------------------------------------------------

        downloaded = []

        for band in requested_bands:

            band_suffix = f"_{band}_10m.jp2"

            match = next(
                (
                    item
                    for item in files
                    if item.get(
                        "Name",
                        "",
                    ).endswith(band_suffix)
                ),
                None,
            )

            if match is None:
                raise FileNotFoundError(
                    f"Could not find the 10-metre "
                    f"{band} band in {product_name}."
                )

            filename = match["Name"]

            destination = (
                output_dir / filename
            )

            if _is_valid_band(destination, band):
                print(
                    f"Already downloaded: {filename}"
                )

                downloaded.append(destination)
                continue

            # The node metadata must provide its actual URI.
            node_uri = (
                match.get("Nodes", {}).get("uri")
            )

            print("\nMatched band:")
            print(f"Band: {band}")
            print(f"Filename: {filename}")
            print(f"Node URI: {node_uri}")

            if not node_uri:
                raise ValueError(
                    f"No node URI was provided for "
                    f"{filename}. Inspect the Copernicus "
                    "node metadata before downloading."
                )

            # Do not assume a URL structure when the returned
            # URI can be used to identify the exact node.
            if not node_uri.endswith("/Nodes"):
                raise ValueError(
                    "Unexpected node URI format: "
                    f"{node_uri}"
                )

            file_url = (
                node_uri[:-len("/Nodes")]
                + "/$value"
            )

            print(f"Download URL: {file_url}")
            print(f"Downloading {band}: {filename}")

            download_metrics = {
                "band": band,
                "cache_hit": False,
            }
            with timed_stage(
                "satellite_band_acquisition",
                f"band_download_{band}",
                attributes=download_metrics,
            ):
                download_metrics["download_bytes"] = await download_file(
                    client,
                    file_url,
                    headers,
                    destination,
                )

            print(f"Saved: {destination}")

            downloaded.append(destination)

        print(
            f"\nDownloaded or verified "
            f"{len(downloaded)} band(s)."
        )

        _write_band_manifest(
            output_dir,
            product_id,
            odata_id,
            requested_bands,
        )

        return output_dir


# ============================================================
# COMMAND-LINE INTERFACE
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description=(
            "Download Sentinel-2 10 m bands "
            "from Copernicus Data Space."
        )
    )

    parser.add_argument(
        "--product-id",
        required=True,
        help=(
            "Copernicus product UUID or Sentinel-2 "
            "product name from the catalogue."
        ),
    )

    parser.add_argument(
        "--location",
        required=True,
        help=(
            "Location name, for example "
            "Mysuru_Karnataka."
        ),
    )

    parser.add_argument(
        "--bands",
        nargs="+",
        choices=REQUIRED_BANDS,
        default=list(REQUIRED_BANDS),
        help=(
            "Bands to download. Defaults to "
            "B02 B03 B04 B08."
        ),
    )

    args = parser.parse_args()

    try:
        asyncio.run(
            download_product_bands(
                product_id=args.product_id,
                location=args.location,
                bands=tuple(args.bands),
            )
        )

    except (
        httpx.HTTPError,
        ValueError,
        FileNotFoundError,
        KeyError,
        RuntimeError,
    ) as error:
        raise SystemExit(
            f"Download failed: {error}"
        ) from error


if __name__ == "__main__":
    main()