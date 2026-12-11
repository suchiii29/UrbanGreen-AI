import asyncio
from pathlib import Path
from urllib.parse import quote

import httpx

from backend.cdse_auth import get_access_token


PRODUCT_ID = "b003bbf2-494b-49f3-9eea-b92f45376ac7"

BASE_URL = (
    "https://download.dataspace.copernicus.eu/odata/v1/"
    f"Products({PRODUCT_ID})/Nodes"
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent

OUTPUT_DIR = PROJECT_ROOT / "data" / "satellite" / "raw"


async def list_folder(client, url, headers):
    response = await client.get(url, headers=headers)
    response.raise_for_status()
    return response.json().get("result", [])


def find_item(items, name):
    for item in items:
        if item.get("Name") == name:
            return item

    raise RuntimeError(f"Could not find {name}")


async def download_file(client, url, headers, destination):
    print(f"\nDownloading: {destination.name}")

    async with client.stream("GET", url, headers=headers) as response:
        response.raise_for_status()

        total_bytes = 0

        with destination.open("wb") as output:
            async for chunk in response.aiter_bytes(chunk_size=1024 * 1024):
                output.write(chunk)
                total_bytes += len(chunk)

    size_mb = total_bytes / (1024 * 1024)

    print(f"Saved: {destination}")
    print(f"Size: {size_mb:.2f} MB")


async def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    token = await get_access_token()
    headers = {"Authorization": f"Bearer {token}"}

    async with httpx.AsyncClient(
        timeout=300.0,
        follow_redirects=True,
    ) as client:

        # Find the SAFE product folder
        products = await list_folder(client, BASE_URL, headers)
        safe = products[0]
        safe_url = safe["Nodes"]["uri"]

        # Navigate to GRANULE
        safe_items = await list_folder(client, safe_url, headers)
        granule = find_item(safe_items, "GRANULE")
        granule_url = granule["Nodes"]["uri"]

        # Navigate to the granule containing the image data
        granules = await list_folder(client, granule_url, headers)
        granule_folder = granules[0]
        image_url = granule_folder["Nodes"]["uri"]

        # Navigate to IMG_DATA
        image_items = await list_folder(client, image_url, headers)
        img_data = find_item(image_items, "IMG_DATA")
        img_url = img_data["Nodes"]["uri"]

        # Navigate to R10m
        resolution_items = await list_folder(client, img_url, headers)
        r10m = find_item(resolution_items, "R10m")
        r10m_url = r10m["Nodes"]["uri"]

        # Locate the B04 and B08 files
        files = await list_folder(client, r10m_url, headers)

        required_bands = ["B04", "B08"]

        for band in required_bands:
            suffix = f"_{band}_10m.jp2"

            matches = [
                item for item in files
                if item.get("Name", "").endswith(suffix)
            ]

            if not matches:
                raise RuntimeError(f"Could not find the {band} image.")

            filename = matches[0]["Name"]
            encoded_name = quote(filename, safe="")

            download_url = f"{r10m_url}({encoded_name})/$value"
            destination = OUTPUT_DIR / filename

            if destination.exists() and destination.stat().st_size > 0:
                print(f"\nAlready downloaded: {destination.name}")
                continue

            await download_file(
                client,
                download_url,
                headers,
                destination,
            )

    print("\nSUCCESS: Both required satellite bands are ready.")
    print(f"Output folder: {OUTPUT_DIR}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except RuntimeError as error:
        raise SystemExit(f"Download failed: {error}") from None