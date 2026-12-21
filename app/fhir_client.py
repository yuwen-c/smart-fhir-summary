import asyncio
import base64
import json
from typing import Any

import httpx

HTTP_TIMEOUT_SECONDS = 10.0


class FHIRUnauthorizedError(Exception):
    """醫院 FHIR Server 回傳 401（Token 過期或無效）。"""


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


async def _fetch_json(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    response = await client.get(url)
    if response.status_code == 401:
        raise FHIRUnauthorizedError("FHIR Server 回傳 401 Unauthorized")
    response.raise_for_status()
    return response.json()


def _extract_bundle_entries(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    entries = bundle.get("entry") or []
    return [e["resource"] for e in entries if isinstance(e, dict) and isinstance(e.get("resource"), dict)]


async def fetch_practitioner_name(iss: str, access_token: str, fhir_user: str | None) -> str | None:
    """若 fhirUser 為 Practitioner/{id}，向 FHIR Server 查出醫師真實姓名；失敗則回傳原值。"""
    if not fhir_user or not fhir_user.startswith("Practitioner/"):
        return fhir_user
    url = f"{iss.rstrip('/')}/{fhir_user}"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/fhir+json, application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        names = data.get("name") or []
        if not names:
            return fhir_user
        first = names[0]
        if first.get("text"):
            return str(first["text"]).strip()
        prefix = " ".join(first.get("prefix") or []).strip()
        given = " ".join(first.get("given") or []).strip()
        family = str(first.get("family") or "").strip()
        full = " ".join(part for part in [prefix, given, family] if part).strip()
        return full or fhir_user
    except Exception:
        return fhir_user


async def fetch_patient_bundle(iss: str, access_token: str, patient_id: str) -> dict[str, Any]:
    """並發向醫院 FHIR Server 取得 Patient、Observation、Condition 與 MedicationRequest。"""
    base = iss.rstrip("/")
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/fhir+json, application/json",
    }

    target_obs_codes = "85354-9,55284-4,4548-4,2339-0,2345-7,15074-8,39156-5"
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, headers=headers) as client:
        patient_task = _fetch_json(client, f"{base}/Patient/{patient_id}")
        obs_task = _fetch_json(
            client,
            f"{base}/Observation?patient={patient_id}&code={target_obs_codes}&_sort=-date&_count=50",
        )
        cond_task = _fetch_json(client, f"{base}/Condition?patient={patient_id}&clinical-status=active")
        med_task = _fetch_json(client, f"{base}/MedicationRequest?patient={patient_id}&status=active")

        results = await asyncio.gather(
            patient_task,
            obs_task,
            cond_task,
            med_task,
            return_exceptions=True,
        )

    for res in results:
        if isinstance(res, FHIRUnauthorizedError):
            raise res

    if isinstance(results[0], Exception):
        raise results[0]

    patient_resource = results[0]
    observations = [] if isinstance(results[1], Exception) else _extract_bundle_entries(results[1])
    conditions = [] if isinstance(results[2], Exception) else _extract_bundle_entries(results[2])
    medications = [] if isinstance(results[3], Exception) else _extract_bundle_entries(results[3])

    return {
        "patient": patient_resource,
        "observations": observations,
        "conditions": conditions,
        "medications": medications,
    }
