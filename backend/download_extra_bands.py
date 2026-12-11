import asyncio
from pathlib import Path

import httpx

from backend.cdse_auth import get_access_token


# ============================================================
# PROJECT CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

OUTPUT_DIR = PROJECT_ROOT / "data" / "satellite" / "raw"

PRODUCT_ID = "b003bbf2-494b-49f3-9eea-b92f45376ac7"

BASE_URL = (
    "https://download.dataspace.copernicus.eu/odata/v1/"
    f"Products({PRODUCT_ID})/Nodes"
)

# Download only the missing 10-metre bands.
BANDS_TO_DOWNLOAD = ["B02", "B03"]


# ============================================================
# COPERNICUS PRODUCT NAVIGATION
# ============================================================

async def list_folder(client, url, headers):
    response = await client.get(url, headers=headers)
    response.raise_for_status()
    return response.json().get("result", [])


async def find_child(client, parent_url, name, headers):
    contents = await list_folder(client, parent_url, headers)

    for item in contents:
        if item["Name"] == name:
            return item

    raise FileNotFoundError(
        f"Could not find {name} inside {parent_url}"
    )


# ============================================================
# DOWNLOAD A SINGLE BAND
# ============================================================

async def download_band(client, url, headers, destination):
    if destination.exists():
        print(f"Already exists; skipping: {destination.name}")
        return

    async with client.stream(
        "GET",
        url,
        headers=headers,
    ) as response:
        response.raise_for_status()

        with destination.open("wb") as output_file:
            async for chunk in response.aiter_bytes(
                chunk_size=1024 * 1024
            ):
                output_file.write(chunk)

    print(f"Downloaded: {destination.name}")


# ============================================================
# MAIN
# ============================================================

async def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    token = await get_access_token()

    headers = {
        "Authorization": f"Bearer {token}"
    }

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(120.0)
    ) as client:

        # Find the SAFE product folder.
        product_folder = await find_child(
            client,
            BASE_URL,
            "S2B_MSIL2A_20260512T050649_N0512_R019_T43PGQ_20260512T085408.SAFE",
            headers,
        )

        safe_url = (
            f"{BASE_URL}({product_folder['Name']})/Nodes"
        )

        # Navigate into GRANULE.
        granule_folder = await find_child(
            client, safe_url, "GRANULE", headers
        )

        granule_url = (
            f"{safe_url}({granule_folder['Name']})/Nodes"
        )

        granules = await list_folder(
            client, granule_url, headers
        )

        if not granules:
            raise FileNotFoundError(
                "No granule folder found."
            )

        granule = granules[0]

        image_url = (
            f"{granule_url}({granule['Name']})/Nodes"
        )

        # Navigate into IMG_DATA/R10m.
        img_data = await find_child(
            client, image_url, "IMG_DATA", headers
        )

        img_url = (
            f"{image_url}({img_data['Name']})/Nodes"
        )

        resolutions = await list_folder(
            client, img_url, headers
        )

        r10m = next(
            (
                folder
                for folder in resolutions
                if folder["Name"] == "R10m"
            ),
            None,
        )

        if not r10m:
            raise FileNotFoundError(
                "The R10m folder was not found."
            )

        r10m_url = (
            f"{img_url}({r10m['Name']})/Nodes"
        )

        files = await list_folder(
            client, r10m_url, headers
        )

        # Match the requested bands to their original files.
        for band in BANDS_TO_DOWNLOAD:
            source_file = next(
                (
                    item
                    for item in files
                    if f"_{band}_10m.jp2" in item["Name"]
                ),
                None,
            )

            if source_file is None:
                raise FileNotFoundError(
                    f"Could not find the {band} 10m image."
                )

            destination = (
                OUTPUT_DIR
                / f"T43PGQ_20260512T050649_{band}_10m.jp2"
            )

            download_url = (
                f"{r10m_url}({source_file['Name']})/$value"
            )

            print(f"\nPreparing to download {band}...")

            await download_band(
                client,
                download_url,
                headers,
                destination,
            )

    print("\nExtra-band download process completed!")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except RuntimeError as error:
        raise SystemExit(f"Download failed: {error}") from None