import asyncio

import httpx

from backend.cdse_auth import get_access_token


async def main():
    try:
        token = await get_access_token()

        if token:
            print("SUCCESS: Copernicus authentication worked.")
            print("An access token was received. Its value is hidden.")

    except RuntimeError as error:
        print(f"Authentication failed: {error}")

    except httpx.HTTPError as error:
        print(
            "Authentication could not be completed because of a "
            f"network error ({type(error).__name__})."
        )


if __name__ == "__main__":
    asyncio.run(main())