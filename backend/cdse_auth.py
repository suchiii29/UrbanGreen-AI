import json
import logging
import os

import httpx
from dotenv import load_dotenv

from backend.timing import timed_stage


logger = logging.getLogger(__name__)

# Load environment variables from the project root
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(PROJECT_ROOT, ".env"))

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)


async def get_access_token() -> str:
    """Authenticate with Copernicus and return an access token."""

    username = os.getenv("CDSE_USERNAME")
    password = os.getenv("CDSE_PASSWORD")

    if not username or not password:
        raise RuntimeError(
            "Copernicus credentials are missing from the project-root .env file."
        )

    payload = {
        "client_id": "cdse-public",
        "username": username,
        "password": password,
        "grant_type": "password",
    }

    try:
        with timed_stage("cdse_authentication", "token_request"):
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(TOKEN_URL, data=payload)
                response.raise_for_status()
    except httpx.HTTPStatusError as error:
        try:
            response_data = error.response.json()
        except (json.JSONDecodeError, ValueError):
            response_data = {}
        if not isinstance(response_data, dict):
            response_data = {}

        error_code = response_data.get("error")
        safe_error_code = (
            error_code
            if isinstance(error_code, str) and error_code in {
                "invalid_grant",
                "invalid_client",
                "invalid_request",
                "unauthorized_client",
                "unsupported_grant_type",
            }
            else "unknown"
        )
        description = response_data.get("error_description", "")
        account_setup_incomplete = (
            safe_error_code == "invalid_grant"
            and isinstance(description, str)
            and "account is not fully set up" in description.lower()
        )

        logger.warning(
            "CDSE token request rejected: status=%s error=%s",
            error.response.status_code,
            safe_error_code,
        )

        if account_setup_incomplete:
            raise RuntimeError(
                "Copernicus Data Space account setup is incomplete. "
                "Sign in to CDSE and finish the required account setup, "
                "then retry authentication."
            ) from error

        raise RuntimeError(
            "Copernicus Data Space authentication failed "
            f"(HTTP {error.response.status_code}, "
            f"error={safe_error_code}). "
            "Check the account credentials, required account setup, "
            "and any enabled two-factor authentication."
        ) from error

    try:
        token_data = response.json()
    except (json.JSONDecodeError, ValueError) as error:
        logger.warning(
            "CDSE token request returned invalid JSON: status=%s",
            response.status_code,
        )
        raise RuntimeError(
            "Copernicus Data Space returned an invalid token response."
        ) from error

    if not isinstance(token_data, dict):
        logger.warning("CDSE token request returned an unexpected JSON shape.")
        raise RuntimeError(
            "Copernicus Data Space returned an invalid token response."
        )

    access_token = token_data.get("access_token")

    if not isinstance(access_token, str) or not access_token:
        logger.warning("CDSE token response did not contain an access token.")
        raise RuntimeError("Copernicus did not return an access token.")

    return access_token