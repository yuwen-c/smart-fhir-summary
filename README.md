# 門診病歷重點摘要系統（SMART on FHIR）

串接 **SMART on FHIR（Provider EHR Launch）** 的臨床輔助系統，協助醫師在有限的門診時間內，透過合法授權即時彙整病患的 FHIR R4 資料，並以視覺化量尺一眼掌握異常血壓、血糖、BMI 與多重用藥風險。

---

## 1. 專案動機

一直對智慧醫療與醫療資訊整合領域很有興趣。在參與 **WebConf Taiwan 2026** 的智慧醫療議程（SMART on FHIR 主題）後，深入了解了 FHIR 標準如何解決醫院系統孤島與跨院資料交換的痛點，也認識到公開標準的 **SMART Health IT Sandbox**（內建 Synthea 合成病歷資料）可供開發者進行真實協議串接，因此決定動手實作這個專案，完整走通從 OAuth 2.0 授權、FHIR R4 API 聚合、臨床異常判讀到稽核紀錄的端到端流程。

---

## 2. 場景與想解決的問題

台灣醫院門診診次高，單一診次常需看診數十至上百名病患，每位病患平均問診時間極為有限。傳統門診系統（EHR / HIS）多為表單式與多分頁設計，病患的生命徵象、檢驗數據、既有診斷與目前用藥往往分散在不同頁籤中，醫師很難在短短幾分鐘內人工比對並一眼掌握所有異常指標。

本系統透過串接標準 **FHIR** 介面，在不更動醫院既有 HIS 系統的前提下：
- 經由醫院合法授權與最小權限控管（`patient/*.rs`），安全取得當前看診病患的臨床資料。
- 將分散的原始 FHIR JSON 轉化為**視覺化異常量尺與看診摘要儀表板**。
- 協助醫師一眼掌握高血壓、血糖／HbA1c 異常、BMI 過高與多重用藥等風險，**將寶貴的門診時間留給問診與臨床判斷，而不是花時間在資料搜尋查找**。

---

## 3. 系統架構

系統採用 **Provider EHR Launch** 與 **Confidential Client（BFF）** 模式，由醫師從醫院門診系統（EHR）點開本系統，完成 OAuth 2.0 授權後，由後端向醫院 FHIR Server 取得病患資料並視覺化呈現於瀏覽器。

```mermaid
flowchart LR
    Doc["醫師<br/>(瀏覽器)"]
    App["本系統<br/>(門診病歷重點摘要)"]

    subgraph Hospital["醫院端"]
        EHR["EHR<br/>門診系統"]
        Auth["Auth Provider<br/>(OAuth 2.0)"]
        FHIR["FHIR Server<br/>(FHIR R4 API)"]
    end

    Doc -->|"1. 點擊開啟外掛"| EHR
    EHR -->|"2. EHR Launch<br/>(iss + launch)"| App
    App <-->|"3. 問路與換 Token<br/>(.well-known)"| Auth
    App <-->|"4. 帶 Token 取得<br/>病患 FHIR 資料"| FHIR
    Doc <-->|"5. 檢視視覺化<br/>異常摘要"| App
```

> 開發與測試環境中，上述「醫院端」由 **SMART Health IT Sandbox（SMART App Launcher）** 模擬提供。

### 核心架構設計
- **雙層憑證隔離（BFF 模式）**：醫院核發的 `access_token` 全程僅保存於後端資料庫，瀏覽器僅持有 `HttpOnly` Session Cookie，避免前端暴露醫療憑證。
- **動態端點發現（`.well-known/smart-configuration`）**：不寫死醫院授權網址，符合 SMART on FHIR 跨院可移植標準。
- **病歷不落地 ＋ 去識別化稽核（Audit Log）**：遵循醫療個資最小留存原則，病歷資料一律即時查詢不留副本；本地資料庫僅記錄「查詢醫師、時間、目標 `Patient ID`、存取資源類型與狀態」，不含姓名與檢驗明文。

---

## 4. 技術選型

| 技術 | 選用理由 |
| :--- | :--- |
| **Python / FastAPI + `httpx`** | 單次看診需同時呼叫 4 支外部 FHIR API（`Patient`、`Observation`、`Condition`、`MedicationRequest`），透過 `asyncio.gather` 非同步並發查詢可顯著降低等待延遲；且 FastAPI 具備清晰型別驗證與自動 OpenAPI 文件。 |
| **SQLite** | 因病歷不落地，本地 DB 僅儲存輕量的 OAuth `state`、Session 對應與 Audit Log，SQLite 零設定即可運行；資料存取邏輯已獨立封裝於 `app/db.py`，未來可視部署規模抽換為 PostgreSQL 或 MSSQL。 |
| **純 HTML + 原生 JS + 純 CSS 量尺** | 互動聚焦於單一門診病歷重點摘要儀表板，由 FastAPI 直接提供靜態頁面可省去 CORS 與前端打包流程；以純 CSS 實作標準值對照量尺，維持零外部依賴與極快載入速度。 |
| **`uv`** | 現代化 Python 套件管理工具，搭配 `pyproject.toml` 與 `uv.lock` 確保環境可重現，單指令即可啟動服務。 |

---

## 5. 快速啟動

本專案使用 `uv` 管理 Python 環境與相依套件：

```bash
uv run uvicorn app.main:app --reload
```

啟動後開啟瀏覽器前往 [http://127.0.0.1:8000/](http://127.0.0.1:8000/)，點擊 **「模擬醫院門診系統啟動（Provider EHR Launch）」**，即可透過公開測試沙盒（`launch.smarthealthit.org`）選擇模擬醫師與病患並進入門診病歷重點摘要畫面。

---

## 6. 相關文件

- [專案規格書](docs/spec.md)
- [SMART on FHIR 啟動模式說明](docs/launch-modes.md)
- [實作現況](docs/實作現況.md)
- [後端業務需求](docs/後端業務需求.md)
- [前端業務需求](docs/前端業務需求.md)
