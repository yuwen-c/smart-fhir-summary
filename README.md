# SMART on FHIR 臨床看診異常摘要系統

本專案是一個串接 **SMART on FHIR（Provider EHR Launch）** 的臨床輔助後端系統（FastAPI + SQLite + 單頁靜態 HTML），協助醫師於看診時安全取得病患的 FHIR R4 資料，自動完成多資源並發聚合、臨床異常指標判讀與存取稽核紀錄。

## 核心功能

- **SMART Provider EHR Launch（Confidential Client / BFF）**：動態查詢 `.well-known/smart-configuration`，後端驗證 `state`、換取並安全保管醫院 `access_token`，前端僅持有 `HttpOnly` Session Cookie。
- **FHIR R4 並發資料聚合**：透過 `asyncio.gather` 與 `httpx` 並發查詢 `Patient`、`Observation`、`Condition`、`MedicationRequest`，並實作 `CodeableConcept` 多層 fallback 解析。
- **臨床異常預警規則引擎**：依最新量測與有效用藥自動判讀高血壓（≥ 140/90）、血糖／HbA1c 異常（HbA1c ≥ 6.5% 或血糖 ≥ 126）、BMI 過高（≥ 27）與多重用藥提醒（≥ 5 種）。
- **去識別化稽核紀錄（Audit Log）**：不在本地資料庫留存病歷明文，僅持久化記錄查詢醫師、時間、目標 `Patient ID`、存取資源類型與狀態。

## 快速啟動

本專案使用 `uv` 管理 Python 環境與相依套件：

```bash
uv run uvicorn app.main:app --reload
```

啟動後開啟瀏覽器前往 [http://127.0.0.1:8000/](http://127.0.0.1:8000/)，點擊 **「模擬醫院門診系統啟動（Provider EHR Launch）」**，即可透過公開測試沙盒（`launch.smarthealthit.org`）選擇模擬醫師與病患並進入看診摘要畫面。

## 相關文件

- [專案規格書](docs/spec.md)
- [SMART on FHIR 啟動模式說明](docs/launch-modes.md)
- [實作計畫](docs/實作計畫.md)
- [後端業務需求](docs/後端業務需求.md)
- [前端業務需求](docs/前端業務需求.md)
