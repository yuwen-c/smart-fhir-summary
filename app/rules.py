from datetime import date
from typing import Any

BP_PANEL_CODES = {"85354-9", "55284-4"}
SYSTOLIC_CODE = "8480-6"
DIASTOLIC_CODE = "8462-4"
HBA1C_CODES = {"4548-4"}
GLUCOSE_CODES = {"2339-0", "2345-7", "15074-8"}
BMI_CODES = {"39156-5"}


def display_of(codeable_concept: dict[str, Any] | None, fallback: str = "未標示") -> str:
    """FHIR CodeableConcept 多層 fallback 取值：text -> coding[0].display -> coding[0].code。"""
    if not isinstance(codeable_concept, dict):
        return fallback

    text = codeable_concept.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()

    codings = codeable_concept.get("coding") or []
    for coding in codings:
        if not isinstance(coding, dict):
            continue
        display = coding.get("display")
        if isinstance(display, str) and display.strip():
            return display.strip()

    for coding in codings:
        if not isinstance(coding, dict):
            continue
        code = coding.get("code")
        if isinstance(code, str) and code.strip():
            return code.strip()

    return fallback


def _extract_codes(codeable_concept: dict[str, Any] | None) -> set[str]:
    if not isinstance(codeable_concept, dict):
        return set()
    codes: set[str] = set()
    for coding in codeable_concept.get("coding") or []:
        if isinstance(coding, dict) and coding.get("code"):
            codes.add(str(coding["code"]))
    return codes


def _format_patient_name(patient: dict[str, Any]) -> str:
    names = patient.get("name") or []
    if not names:
        return "未提供姓名"
    first = names[0]
    if first.get("text"):
        return str(first["text"]).strip()
    given = " ".join(first.get("given") or []).strip()
    family = str(first.get("family") or "").strip()
    full = f"{given} {family}".strip()
    return full or "未提供姓名"


def _calculate_age(birth_date_str: str | None, reference_date_str: str | None = None) -> int | None:
    if not birth_date_str:
        return None
    try:
        dob = date.fromisoformat(birth_date_str[:10])
        ref = date.fromisoformat(reference_date_str[:10]) if reference_date_str else date.today()
    except ValueError:
        return None
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def _obs_date(obs: dict[str, Any]) -> str | None:
    raw = obs.get("effectiveDateTime") or obs.get("issued")
    if isinstance(raw, str) and len(raw) >= 10:
        return raw[:10]
    return None


def _extract_vitals(observations: list[dict[str, Any]]) -> dict[str, Any]:
    bp: dict[str, Any] | None = None
    hba1c: dict[str, Any] | None = None
    glucose: dict[str, Any] | None = None
    bmi: dict[str, Any] | None = None

    for obs in observations:
        codes = _extract_codes(obs.get("code"))
        obs_dt = _obs_date(obs)

        if bp is None and codes & BP_PANEL_CODES:
            sys_val = None
            dia_val = None
            for comp in obs.get("component") or []:
                comp_codes = _extract_codes(comp.get("code"))
                val = (comp.get("valueQuantity") or {}).get("value")
                if val is None:
                    continue
                if SYSTOLIC_CODE in comp_codes:
                    sys_val = round(float(val), 1)
                elif DIASTOLIC_CODE in comp_codes:
                    dia_val = round(float(val), 1)
            if sys_val is not None or dia_val is not None:
                bp = {
                    "systolic": sys_val,
                    "diastolic": dia_val,
                    "unit": "mmHg",
                    "date": obs_dt,
                }

        vq = obs.get("valueQuantity") or {}
        val = vq.get("value")
        if val is None:
            continue

        if hba1c is None and codes & HBA1C_CODES:
            hba1c = {
                "value": round(float(val), 2),
                "unit": vq.get("unit") or "%",
                "date": obs_dt,
            }
        elif glucose is None and codes & GLUCOSE_CODES:
            glucose = {
                "value": round(float(val), 1),
                "unit": vq.get("unit") or "mg/dL",
                "date": obs_dt,
            }
        elif bmi is None and codes & BMI_CODES:
            bmi = {
                "value": round(float(val), 1),
                "unit": vq.get("unit") or "kg/m2",
                "date": obs_dt,
            }

    return {
        "bloodPressure": bp,
        "hba1c": hba1c,
        "glucose": glucose,
        "bmi": bmi,
    }


def _parse_conditions(conditions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for cond in conditions:
        onset = cond.get("onsetDateTime") or cond.get("recordedDate")
        result.append(
            {
                "name": display_of(cond.get("code")),
                "status": display_of(cond.get("clinicalStatus"), fallback="active"),
                "onsetDate": onset[:10] if isinstance(onset, str) and len(onset) >= 10 else None,
            }
        )
    return result


def _parse_medications(medications: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for med in medications:
        med_name = display_of(med.get("medicationCodeableConcept"))
        if med_name == "未標示" and isinstance(med.get("medicationReference"), dict):
            med_name = med["medicationReference"].get("display") or "未標示"
        authored = med.get("authoredOn")
        result.append(
            {
                "name": med_name,
                "status": med.get("status") or "active",
                "authoredOn": authored[:10] if isinstance(authored, str) and len(authored) >= 10 else None,
            }
        )
    return result


def evaluate_clinical_alerts(
    vitals: dict[str, Any],
    medications: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """執行 4 條臨床異常預警規則（高血壓、血糖/HbA1c、BMI、多重用藥）。"""
    alerts: list[dict[str, Any]] = []

    bp = vitals.get("bloodPressure")
    if bp and (
        (bp.get("systolic") is not None and bp["systolic"] >= 140)
        or (bp.get("diastolic") is not None and bp["diastolic"] >= 90)
    ):
        alerts.append(
            {
                "level": "high",
                "code": "HYPERTENSION",
                "title": "高血壓風險",
                "detail": f"最新血壓 {bp.get('systolic')}/{bp.get('diastolic')} mmHg（建議 < 140/90）",
                "recordedDate": bp.get("date"),
            }
        )

    hba1c = vitals.get("hba1c")
    glucose = vitals.get("glucose")
    if hba1c and hba1c["value"] >= 6.5:
        alerts.append(
            {
                "level": "high",
                "code": "HYPERGLYCEMIA",
                "title": "血糖控制異常（HbA1c 偏高）",
                "detail": f"最新 HbA1c {hba1c['value']}{hba1c['unit']}（警戒值 >= 6.5%）",
                "recordedDate": hba1c.get("date"),
            }
        )
    elif glucose and glucose["value"] >= 126:
        alerts.append(
            {
                "level": "high",
                "code": "HYPERGLYCEMIA",
                "title": "血糖偏高提醒",
                "detail": f"最新血糖 {glucose['value']} {glucose['unit']}（警戒值 >= 126 mg/dL）",
                "recordedDate": glucose.get("date"),
            }
        )

    bmi = vitals.get("bmi")
    if bmi and bmi["value"] >= 27:
        alerts.append(
            {
                "level": "medium",
                "code": "HIGH_BMI",
                "title": "BMI 過高提醒",
                "detail": f"最新 BMI {bmi['value']} {bmi['unit']}（肥胖門檻 >= 27）",
                "recordedDate": bmi.get("date"),
            }
        )

    if len(medications) >= 5:
        alerts.append(
            {
                "level": "medium",
                "code": "POLYPHARMACY",
                "title": "多重用藥提醒",
                "detail": f"目前有效用藥共 {len(medications)} 種（>= 5 種建議留意交互作用）",
                "recordedDate": None,
            }
        )

    return alerts


def build_patient_summary(
    practitioner: str,
    patient_resource: dict[str, Any],
    observations: list[dict[str, Any]],
    conditions: list[dict[str, Any]],
    medications: list[dict[str, Any]],
) -> dict[str, Any]:
    birth_date = patient_resource.get("birthDate")
    raw_deceased_dt = patient_resource.get("deceasedDateTime")
    deceased_date = (
        raw_deceased_dt[:10]
        if isinstance(raw_deceased_dt, str) and len(raw_deceased_dt) >= 10
        else None
    )
    deceased = bool(deceased_date or patient_resource.get("deceasedBoolean") is True)

    vitals = _extract_vitals(observations)
    parsed_conditions = _parse_conditions(conditions)
    parsed_medications = _parse_medications(medications)
    alerts = evaluate_clinical_alerts(vitals, parsed_medications)

    return {
        "practitioner": practitioner,
        "patient": {
            "id": patient_resource.get("id"),
            "name": _format_patient_name(patient_resource),
            "gender": patient_resource.get("gender") or "unknown",
            "birthDate": birth_date,
            "age": _calculate_age(birth_date, reference_date_str=deceased_date),
            "deceased": deceased,
            "deceasedDate": deceased_date,
        },
        "alerts": alerts,
        "vitals": vitals,
        "conditions": parsed_conditions,
        "medications": parsed_medications,
    }
