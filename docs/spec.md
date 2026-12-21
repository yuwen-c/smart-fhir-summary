# SMART on FHIR 臨床看診異常摘要系統 — 專案規格書

> 核心模式：**Provider EHR Launch（醫師院內啟動）** ＋ **Backend-for-Frontend（Confidential Client）**

---

## 1. 專案概述

本專案是一個串接 **SMART on FHIR** 的第三方後端服務（搭配極簡前端畫面），模擬醫師在門診系統（EHR）看診時，一鍵開啟外部臨床輔助工具，由後端安全取得該名病患的 FHIR 資料，並自動完成多資源聚合、異常數值預警與稽核紀錄（Audit Log）。

---

## 2. 解決的痛點

### 臨床端痛點
- **看診時間極短（3 分鐘）**：醫師在門診系統裡往往需要在多個分頁之間切換，才能拼湊出病患的血壓趨勢、檢驗異常、既有診斷與目前用藥。
- **原始 FHIR 資料分散且不易直讀**：同一個病人的資料分散在 `Patient`、`Observation`、`Condition`、`MedicationRequest` 等多支 API，且欄位內含複雜的 `CodeableConcept` 結構，不適合直接呈現給臨床人員。

### 醫院 IT 與後端架構痛點
- **舊 HIS 難以直接改動**：醫院核心病歷系統歷史悠久，透過標準化的 **FHIR Server** 與 **SMART on FHIR** 介面，外部新應用不需要動到舊系統就能安全整合。
- **資安與合規要求高**：
  - 醫療個資存取不能將 `access_token` 暴露在前端瀏覽器（須由後端擔任 Confidential Client）。
  - 醫院高度重視**稽核軌跡（Audit Log）**，必須清楚記錄「哪位醫師、在何時、查詢了哪位病患的哪些資料」。

---

## 3. 牽涉到的角色與系統架構

整個系統分為**醫院端**與**本系統（外部臨床輔助應用）**兩大邊界，共 5 個核心角色：

| 角色 | 所屬邊界 | 職責說明 |
| :--- | :--- | :--- |
| **醫師（使用者）** | 使用者 | 在門診系統看診，點擊開啟本系統並檢視異常摘要與預警。 |
| **EHR / HIS 系統** | 醫院端 | 醫師日常使用的門診看診畫面，背後連接醫院原本的舊病歷資料庫。負責在醫師點擊外掛時，帶出 `iss` 與 `launch` 參數啟動外部 App。 |
| **Auth Provider（授權伺服器）** | 醫院端 | 醫院的門禁與身分驗證系統（OAuth 2.0）。確認醫師身分與授權範圍（Scope）後，核發 `access_token` 給外部 App。 |
| **FHIR Server（資料 API 伺服器）** | 醫院端 | 醫院對外提供的標準資料窗口，將舊系統資料轉譯成國際標準 FHIR JSON 格式；驗證 Token 合法後提供病歷查詢。 |
| **本系統（後端 ＋ 極簡前端）** | 外部系統（本專案） | **後端（主角）**：負責 OAuth 授權換 Token、並發呼叫多支 FHIR API、解析資料、執行臨床異常規則、寫入 Audit Log。<br>**前端**：極簡畫面，只負責呈現後端整理好的摘要與預警，不碰 Token。 |

> **測試環境說明**：開發與測試時，使用公開的 [SMART Health IT Sandbox (`launch.smarthealthit.org`)](https://launch.smarthealthit.org/)，由沙盒一次模擬醫院端的 **EHR 啟動器 ＋ Auth Provider ＋ FHIR Server**（內含大量合成的虛擬病患假資料，無真實個資外洩風險）。

### 系統架構圖

```mermaid
flowchart TB
    Doctor["醫師 (使用者)"]

    subgraph Hospital["醫院端 (測試環境由 SMART Sandbox 模擬)"]
        EHR["1. EHR / HIS 系統<br/>醫師看診畫面 (背後連著舊病歷 DB)"]
        Auth["2. Auth Provider (授權伺服器)<br/>醫院門禁：驗醫師身分、發 OAuth Token"]
        FHIR["3. FHIR Server (標準資料窗口)<br/>驗過 Token 後，回傳標準 FHIR JSON"]

        EHR -.->|"院內資料同步 / 轉譯"| FHIR
        Auth -.->|"核發 Token，供 FHIR Server 驗證"| FHIR
    end

    subgraph YourApp["外部第三方系統 (本專案)"]
        FE["4. 極簡前端 (Web UI)<br/>呈現異常預警與看診摘要"]
        BE["5. 後端服務 (Backend API)<br/>OAuth Client + 聚合與異常規則引擎"]
        DB["本地資料庫 (SQLite / Postgres)<br/>存 Session、Token、Audit Log"]

        FE <--> BE
        BE <--> DB
    end

    Doctor -->|"A. 登入看診<br/>點擊開啟外掛"| EHR
    EHR -->|"B. EHR Launch<br/>(帶 iss + launch)"| BE
    BE <-->|"C. .well-known 問路<br/>與換取 Token"| Auth
    BE <-->|"D. 帶 Token<br/>撈病患資料"| FHIR
    Doctor -->|"E. 檢視整理好的<br/>異常摘要"| FE
```

---

## 4. 使用者操作流程（User Story）與資料流向

### 文字版操作流程
1. **看診前（與 FHIR 無關）**：醫師以個人身分登入醫院門診系統（EHR / HIS）。病患 A 進入診間，醫師在門診系統調出病患 A 的基本就醫紀錄。
2. **啟動本系統（Provider EHR Launch）**：醫師在門診系統中點擊開啟本系統（全程使用醫師身分，**不需病患 A 登入或操作**）。
3. **自動授權驗證**：門診系統將「醫師身分 ＋ 目前看診對象（病患 A）」打包在 `launch` 參數中導向本系統後端；後端先向醫院的 `.well-known/smart-configuration` 問路，再透過 Auth Provider 完成驗證並換取 `access_token` 與 `patient_id`。
4. **後端資料聚合與規則判斷**：本系統後端帶著 `access_token` 並發呼叫 FHIR Server，取得病患 A 的基本資料、生命徵象、診斷與用藥；解析欄位後執行預設的臨床異常規則（例如高血壓、高血糖標記），並將本次查詢寫入 **Audit Log**。
5. **臨床檢視**：本系統前端呈現整理好的「看診重點摘要與異常警告」，醫師可在門診系統旁對照檢視，快速掌握病患風險。

### 時序與資料流向圖

```mermaid
sequenceDiagram
    actor Doctor as 醫師
    participant EHR as 醫院門診系統 (EHR)
    participant Auth as 醫院 Auth Provider
    participant FHIR as 醫院 FHIR Server
    participant BE as 本系統後端 (主角)
    participant DB as 本系統 DB
    participant FE as 本系統前端

    Note over Doctor,EHR: 階段一：日常門診操作 (與 FHIR 無關)
    Doctor->>EHR: 登入醫師帳號，調出病患 A 病歷

    Note over Doctor,FE: 階段二：EHR Launch 與 OAuth 2.0 授權
    Doctor->>EHR: 點擊開啟本系統
    EHR->>BE: GET /auth/launch?iss=醫院網址&launch=臨時代碼
    BE->>FHIR: 問路 GET /.well-known/smart-configuration
    FHIR-->>BE: 回傳 authorize 與 token 端點
    BE-->>EHR: 302 導向 Auth Provider (帶 client_id, scope, launch, state)
    EHR->>Auth: 驗證醫師 Session 與病患 A Context
    Auth-->>BE: 302 導回 /auth/callback?code=xxx&state=yyy
    BE->>Auth: POST /token (以 code 換取 Token)
    Auth-->>BE: 回傳 access_token + patient_id (病患 A)
    BE->>DB: 安全儲存 Session 與 Token
    BE-->>FE: 導向摘要主頁 (建立安全 Session Cookie)

    Note over Doctor,FE: 階段三：後端撈取、異常判讀與稽核
    FE->>BE: GET /api/patient-summary
    BE->>FHIR: 帶 Token 並發呼叫<br/>GET /Patient/{id}<br/>GET /Observation?patient={id}<br/>GET /Condition?patient={id}<br/>GET /MedicationRequest?patient={id}
    FHIR-->>BE: 回傳多份原始 FHIR JSON
    BE->>BE: 解析 CodeableConcept + 執行異常預警規則
    BE->>DB: 寫入 Audit Log (醫師、時間、病患 A、查詢資源)
    BE-->>FE: 回傳結構化摘要與異常警告 JSON
    FE-->>Doctor: 畫面顯示病患 A 健康摘要與風險提示
```

---

## 5. 系統啟動方式與操作入口

本專案支援兩種啟動方式，底層走的都是同一套標準 **Provider EHR Launch** 流程：

### 方式一：從官方沙盒手動啟動（標準驗證方式）
用來驗證系統能對接標準 SMART on FHIR 醫院環境：
1. 打開 [https://launch.smarthealthit.org/](https://launch.smarthealthit.org/)。
2. **Launch Type** 選擇 **Provider EHR Launch**。
3. 選擇一位模擬醫師與模擬病患（或留空，啟動時現場挑選）。
4. 在 **App Launch URL** 欄位填入本機後端網址（例如 `http://localhost:8000/auth/launch`）。
5. 點擊 **Launch**，由沙盒模擬醫院 EHR 帶參數啟動本專案。

### 方式二：本系統獨立入口頁一鍵啟動（主要使用入口）
提供獨立入口畫面，免去每次手動切換至沙盒頁面與輸入網址的步驟：
1. 在本系統首頁（`http://localhost:8000/`）提供乾淨的入口畫面，放置一顆 **「模擬醫院門診系統啟動 (EHR Launch)」** 按鈕。
2. 按鈕連結已預先帶入 `launch.smarthealthit.org` 的 EHR Launch 參數與本機 `/auth/launch` 網址。
3. 點擊按鈕後，自動觸發沙盒的 Provider EHR Launch（可選擇直接帶入預設病患，或跳出沙盒選單現場挑病患），授權完成後自動回到本系統的「看診 3 分鐘摘要」畫面。

---

## 6. 後端架構與資安設計（DB、雙層憑證、異常規則）

### 6.1 資料庫設計原則（為什麼需要 DB，但「不存病歷」）
- **病歷資料不落地（Data Minimization）**：病患的診斷、檢驗、用藥屬於高度敏感個資（PHI），一律由後端即時向醫院 FHIR Server 查詢，不在本專案資料庫留存副本。
- **本地輕量資料庫（SQLite）只存兩類系統營運資料**：
  1. **稽核紀錄（`audit_logs`）**：持久化記錄「查詢醫師識別、時間、目標 `Patient ID`、存取的 Resource 類型」（只記 ID，不記姓名與檢驗明文）。
  2. **OAuth State 與登入 Session（`sessions`）**：保護 OAuth 流程防 CSRF，並在後端安全保管憑證對應關係。

### 6.2 雙層憑證架構（App Session vs. FHIR `access_token`）
本專案採用 **Confidential Client / BFF** 模式，將「App 內部登入狀態」與「醫院病歷存取權限」嚴格分離：

| 憑證 | 核發者 | 用途 | 存放位置 |
| :--- | :--- | :--- | :--- |
| **`access_token`** | **醫院 Auth Provider** | 讓你的後端向**醫院 FHIR Server** 撈取病患資料 | **僅存於後端 DB**（絕不傳給瀏覽器） |
| **`session_id` (Cookie)** | **本專案後端** | 讓前端瀏覽器與**本專案後端**溝通，維持醫師有效登入狀態 | 瀏覽器 `HttpOnly` Cookie（無意義隨機碼） |

後端資料庫中保存**三合一的對應關係**：
```text
[App 核發的 session_id] ──對應──▶ { 醫師身分 + 當前 patient_id, 醫院 FHIR 網址 (iss), 醫院核發的 access_token }
```
如此一來，醫師在 App 內每次操作時，只需帶上 `session_id` Cookie，後端即可查表取出對應的 `access_token` 代為呼叫 FHIR Server，免去重複授權，同時避免前端發生 XSS 時外洩醫院憑證。

### 6.3 臨床異常預警規則（對應 SMART Sandbox 假資料）
`launch.smarthealthit.org` 內建 Synthea 產生的慢性病虛擬病患，本系統預計實作以下 4 條規則（僅供規則引擎實作練習，非臨床診斷依據）：
1. **🔴 高血壓風險**：最新收縮壓 ≥ 140 mmHg 或 舒張壓 ≥ 90 mmHg
2. **🔴 血糖控制異常**：最新 HbA1c ≥ 6.5%（或血糖 ≥ 126 mg/dL）
3. **🟡 BMI 過高提醒**：最新 BMI ≥ 27
4. **🟡 多重用藥提醒（Polypharmacy）**：目前有效的 `MedicationRequest` ≥ 5 種

---

## 7. 預計 MVP 功能清單

- [ ] **系統獨立入口頁**：提供一鍵觸發 Provider EHR Launch 的按鈕，讓操作起點直接從本系統開始。
- [ ] **OAuth 2.0 / SMART Provider EHR Launch**：支援 `.well-known/smart-configuration` 動態發現、`state` 防 CSRF、後端安全換取與保管 Token。
- [ ] **FHIR 資料聚合層**：並發抓取 `Patient`、`Observation`、`Condition`、`MedicationRequest`，並實作 `CodeableConcept` 多層 fallback 解析。
- [ ] **臨床異常預警規則引擎**：內建 4 條可讀性高的規則（高血壓、血糖／HbA1c 異常、BMI 過高、多重用藥提醒）。
- [ ] **稽核紀錄（Audit Log）**：記錄每次查詢的醫師識別碼、時間戳記、目標病患 ID 與存取的 Resource 類型（不記錄敏感明文個資），並提供 `GET /api/audit-logs` 供檢視。
- [ ] **極簡前端頁面**：單頁 HTML 呈現病患基本資訊、異常警告卡片、近期生命徵象、診斷／用藥清單與 Audit Log 檢視入口。
