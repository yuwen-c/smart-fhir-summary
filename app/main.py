import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.db import (
    add_audit_log,
    consume_oauth_state,
    create_session,
    delete_session,
    get_session,
    init_db,
    list_audit_logs,
    save_oauth_state,
)
from app.fhir_client import (
    FHIRUnauthorizedError,
    discover_smart_config,
    exchange_code_for_token,
    extract_practitioner_from_id_token,
    fetch_patient_bundle,
    fetch_practitioner_name,
)
from app.rules import build_patient_summary

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

SMART_CLIENT_ID = os.getenv("SMART_CLIENT_ID", "smart_clinical_app")
SMART_SCOPES = (
    "launch openid fhirUser "
    "patient/Patient.r "
    "patient/Observation.rs "
    "patient/Condition.rs "
    "patient/MedicationRequest.rs"
)
SESSION_COOKIE_NAME = "smart_session_id"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="門診病歷重點摘要系統 (SMART on FHIR)",
    version="0.2.0",
    lifespan=lifespan,
)

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _build_redirect_uri(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}/auth/callback"


def _get_valid_session(request: Request) -> dict:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_id:
        raise HTTPException(status_code=401, detail="尚未登入，請由門診系統啟動")

    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=401, detail="Session 無效，請重新啟動")

    expires_at = datetime.fromisoformat(session["expires_at"])
    if datetime.now(timezone.utc) >= expires_at:
        delete_session(session_id)
        raise HTTPException(status_code=401, detail="登入狀態已過期，請重新啟動")

    return session


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def index_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/summary")
def summary_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "summary.html")


@app.get("/audit")
def audit_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "audit.html")


@app.get("/auth/launch")
async def auth_launch(
    request: Request,
    iss: str = Query(..., description="醫院 FHIR Server 基底網址"),
    launch: str = Query(..., description="EHR 傳入之一次性啟動號碼牌"),
) -> RedirectResponse:
    try:
        smart_config = await discover_smart_config(iss)
    except (httpx.HTTPError, ValueError) as exc:
        error_query = urlencode({"error": f"無法讀取醫院 SMART 設定：{exc}"})
        return RedirectResponse(url=f"/?{error_query}", status_code=302)

    state = secrets.token_urlsafe(32)
    save_oauth_state(
        state=state,
        iss=iss,
        token_endpoint=smart_config["token_endpoint"],
    )

    params = {
        "response_type": "code",
        "client_id": SMART_CLIENT_ID,
        "redirect_uri": _build_redirect_uri(request),
        "scope": SMART_SCOPES,
        "state": state,
        "aud": iss,
        "launch": launch,
    }
    authorize_url = f"{smart_config['authorization_endpoint']}?{urlencode(params)}"
    return RedirectResponse(url=authorize_url, status_code=302)


@app.get("/auth/callback")
async def auth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
) -> RedirectResponse:
    if error:
        msg = error_description or error
        return RedirectResponse(url=f"/?{urlencode({'error': f'授權失敗：{msg}'})}", status_code=302)

    if not code or not state:
        return RedirectResponse(url=f"/?{urlencode({'error': '缺少授權碼或 state 參數'})}", status_code=302)

    state_record = consume_oauth_state(state)
    if not state_record:
        return RedirectResponse(url=f"/?{urlencode({'error': 'state 無效或已使用，請重新啟動'})}", status_code=302)

    try:
        token_data = await exchange_code_for_token(
            token_endpoint=state_record["token_endpoint"],
            code=code,
            redirect_uri=_build_redirect_uri(request),
            client_id=SMART_CLIENT_ID,
        )
    except httpx.HTTPError as exc:
        return RedirectResponse(url=f"/?{urlencode({'error': f'換取 Token 失敗：{exc}'})}", status_code=302)

    access_token = token_data.get("access_token")
    patient_id = token_data.get("patient")
    if not access_token or not patient_id:
        return RedirectResponse(
            url=f"/?{urlencode({'error': '授權回應缺少 access_token 或 patient ID'})}",
            status_code=302,
        )

    raw_practitioner = extract_practitioner_from_id_token(token_data.get("id_token"))
    practitioner_name = await fetch_practitioner_name(
        iss=state_record["iss"],
        access_token=access_token,
        fhir_user=raw_practitioner,
    )
    expires_in = int(token_data.get("expires_in", 3600))
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()

    session_id = secrets.token_urlsafe(32)
    create_session(
        session_id=session_id,
        access_token=access_token,
        patient_id=patient_id,
        practitioner_name=practitioner_name,
        iss=state_record["iss"],
        expires_at=expires_at,
    )

    response = RedirectResponse(url="/summary", status_code=302)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        httponly=True,
        samesite="lax",
        max_age=expires_in,
    )
    return response


@app.post("/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, str]:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id:
        delete_session(session_id)
    response.delete_cookie(key=SESSION_COOKIE_NAME)
    return {"status": "logged_out"}


@app.get("/api/me")
def get_current_session_info(request: Request) -> dict[str, str | None]:
    """回傳目前登入的 Session 摘要（不含 access_token）。"""
    session = _get_valid_session(request)
    return {
        "practitioner": session["practitioner_name"],
        "patient_id": session["patient_id"],
        "iss": session["iss"],
        "expires_at": session["expires_at"],
    }


@app.get("/api/patient-summary")
async def get_patient_summary(request: Request) -> dict:
    """並發撈取 4 項 FHIR 資源、執行臨床異常判讀，並寫入稽核紀錄。"""
    session = _get_valid_session(request)
    resources_label = "Patient,Observation,Condition,MedicationRequest"

    try:
        bundle = await fetch_patient_bundle(
            iss=session["iss"],
            access_token=session["access_token"],
            patient_id=session["patient_id"],
        )
    except FHIRUnauthorizedError:
        delete_session(session["session_id"])
        add_audit_log(
            practitioner_name=session["practitioner_name"],
            patient_id=session["patient_id"],
            resources_accessed=resources_label,
            status="FAILED",
        )
        raise HTTPException(status_code=401, detail="醫院授權憑證已失效，請重新啟動")
    except httpx.HTTPError as exc:
        add_audit_log(
            practitioner_name=session["practitioner_name"],
            patient_id=session["patient_id"],
            resources_accessed=resources_label,
            status="FAILED",
        )
        raise HTTPException(status_code=502, detail=f"讀取醫院 FHIR 資料失敗：{exc}")

    summary = build_patient_summary(
        practitioner=session["practitioner_name"] or "Unknown Practitioner",
        patient_resource=bundle["patient"],
        observations=bundle["observations"],
        conditions=bundle["conditions"],
        medications=bundle["medications"],
    )
    add_audit_log(
        practitioner_name=session["practitioner_name"],
        patient_id=session["patient_id"],
        resources_accessed=resources_label,
        status="SUCCESS",
    )
    return summary


@app.get("/api/audit-logs")
def get_audit_logs(
    q: str | None = Query(default=None, description="搜尋醫師名稱或病患 ID"),
    status: str | None = Query(default=None, description="狀態篩選：SUCCESS / FAILED"),
    page: int = Query(default=1, ge=1, description="頁碼（從 1 開始）"),
    page_size: int = Query(default=20, ge=1, le=100, description="每頁筆數"),
) -> dict:
    """回傳近期去識別化稽核紀錄（支援搜尋、狀態篩選與分頁）。"""
    return list_audit_logs(q=q, status=status, page=page, page_size=page_size)
