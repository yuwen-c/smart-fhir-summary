import base64
import json
from typing import Any

import httpx

HTTP_TIMEOUT_SECONDS = 10.0


async def discover_smart_config(iss: str) -> dict[str, str]:
    """向醫院 FHIR Server 的 .well-known/smart-configuration 問路，取得授權與換 Token 端點。"""
    well_known_url = f"{iss.rstrip('/')}/.well-known/smart-configuration"
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.get(
            well_known_url,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        data = response.json()

    auth_endpoint = data.get("authorization_endpoint")
    token_endpoint = data.get("token_endpoint")
    if not auth_endpoint or not token_endpoint:
        raise ValueError("SMART configuration 缺少 authorization_endpoint 或 token_endpoint")

    return {
        "authorization_endpoint": auth_endpoint,
        "token_endpoint": token_endpoint,
    }


async def exchange_code_for_token(
    token_endpoint: str,
    code: str,
    redirect_uri: str,
    client_id: str,
) -> dict[str, Any]:
    """用授權碼 code 向醫院 Auth Provider 換取 access_token、patient ID 與 id_token。"""
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
    }
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.post(
            token_endpoint,
            data=payload,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()


def extract_practitioner_from_id_token(id_token: str | None) -> str:
    """從 OIDC id_token 的 JWT payload 解析出目前登入醫師的識別資訊。"""
    if not id_token:
        return "Unknown Practitioner"

    parts = id_token.split(".")
    if len(parts) < 2:
        return "Unknown Practitioner"

    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload_b64 + padding).decode("utf-8")
        claims = json.loads(decoded)
    except (ValueError, UnicodeDecodeError):
        return "Unknown Practitioner"

    return (
        claims.get("fhirUser")
        or claims.get("profile")
        or claims.get("name")
        or claims.get("sub")
        or "Unknown Practitioner"
    )
