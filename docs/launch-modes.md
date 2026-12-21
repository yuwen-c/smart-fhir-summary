# SMART on FHIR 兩種啟動模式（Launch Modes）說明

在 SMART on FHIR 規格中，**啟動模式（Launch Mode）**定義的是：**「使用者從哪裡打開你的 App，以及 App 怎麼知道要查哪一位病患」**。

主要分為兩種模式：
1. **Provider EHR Launch（醫師院內啟動）**
2. **Patient Standalone Launch（病患獨立啟動）**

---

## 1. 兩種模式快速對照

| 比較項目 | Provider EHR Launch（醫師院內啟動） | Patient Standalone Launch（病患獨立啟動） |
| :--- | :--- | :--- |
| **使用者** | 醫師、護理師等院內醫護人員 | 病患本人（或獨立登入的醫護） |
| **從哪裡打開** | 從**醫院 EHR 門診系統裡面**點擊按鈕打開 | 使用者**自己打開**外部網頁或手機 App |
| **是否需要病患同意** | **不需要**（由醫師登入身分與 EHR 授權） | **需要**（病患須登入醫院帳號並按同意） |
| **啟動網址參數** | EHR 主動帶入 `iss` ＋ `launch` | 沒有 `launch` 參數（由 App 主動導向醫院登入） |
| **怎麼知道查誰** | `launch` 參數已綁定「目前看診的病患」 | 病患登入後，系統自動綁定「病患本人」 |
| **常見應用場景** | 看診 3 分鐘異常摘要、臨床決策輔助（CDS） | 個人健康存摺、慢病居家記錄、LINE 查詢 |

---

## 2. 常見疑問：Provider EHR Launch 一定要「鑲嵌」在 EHR 裡嗎？

**不一定！** 「是否鑲嵌（iframe）」只是畫面呈現方式，**不是** Provider EHR Launch 的必要條件。

只要滿足以下兩個條件，就是 Provider EHR Launch：
1. **事前登記**：醫院 IT 事先在 EHR 系統中註冊你的外部 App（登記 `client_id`、`Launch URL` 與 `Redirect URI`），並在門診畫面放一個按鈕或選單入口。
2. **由 EHR 帶參數啟動**：當醫師點開按鈕時，EHR 主動呼叫你的 `Launch URL`，並附上 `iss`（醫院 FHIR 網址）與 `launch`（包含醫師與當前病患 Context 的臨時代碼）：
   ```text
   https://你的App/auth/launch?iss=https://hospital.example/fhir&launch=xyz123
   ```

至於打開後的畫面呈現，醫院可以自由選擇：
- **方式 A（內嵌 iframe / 側邊欄）**：最常見，直接嵌在門診系統側邊，醫師不用切換視窗，體驗像原生功能。
- **方式 B（開新分頁 / 獨立視窗）**：點擊按鈕後另開瀏覽器分頁顯示你的 App，醫師在兩個視窗間對照查看。

> **開發測試環境怎麼辦？**  
> 開發與測試時沒有真實醫院的 EHR，可以直接用 `launch.smarthealthit.org` 沙盒首頁：選 **Provider EHR Launch**、填入本機的 `Launch URL`（例如 `http://localhost:8000/auth/launch`），按下沙盒的 **Launch** 按鈕，它就會模擬醫院 EHR（可選內嵌或新視窗）帶參數啟動你的 App。

---

## 3. 兩種模式的流程差異圖

### 模式一：Provider EHR Launch（醫師從 EHR 點開）

```mermaid
flowchart LR
    Doc["醫師<br/>(已在 EHR 看病患 A)"] -->|"1. 點擊 EHR<br/>外掛按鈕"| EHR["醫院 EHR<br/>門診系統"]
    EHR -->|"2. 帶 iss + launch<br/>開啟 App"| App["外部 App<br/>後端"]
    App <-->|"3. 拿 launch 換 Token<br/>(自動知道是病患 A)"| Auth["醫院 Auth<br/>Provider"]
    App <-->|"4. 帶 Token<br/>撈病患 A 資料"| FHIR["醫院 FHIR<br/>Server"]
```

### 模式二：Patient Standalone Launch（病患自己開網頁）

```mermaid
flowchart LR
    Pat["病患 A<br/>(在家開瀏覽器)"] -->|"1. 打開網頁<br/>點「連線醫院」"| App["外部 App<br/>(無 launch 參數)"]
    App -->|"2. 導向醫院<br/>登入與同意頁"| Auth["醫院 Auth<br/>Provider"]
    Pat -->|"3. 登入帳號<br/>並按「同意」"| Auth
    Auth -->|"4. 帶 code 導回<br/>App 換 Token"| App
    App <-->|"5. 帶 Token<br/>撈病患 A 資料"| FHIR["醫院 FHIR<br/>Server"]
```

---

## 4. 實戰：怎麼用 Provider EHR Launch？（沙盒測試與後端步驟）

### 一、在 `launch.smarthealthit.org` 沙盒端怎麼操作
1. 打開 [https://launch.smarthealthit.org/](https://launch.smarthealthit.org/)。
2. **Launch Type** 選擇 **Provider EHR Launch**。
3. **Patient / Provider**：任選一位模擬病患與模擬醫師（或留空，啟動時沙盒會跳畫面讓你選）。
4. **App Launch URL**：填入你本機後端的啟動端點，例如：
   ```text
   http://localhost:8000/auth/launch
   ```
5. 點擊下方的 **Launch** 按鈕，沙盒就會模擬醫院 EHR，自動呼叫你的 `/auth/launch` 並帶入 `iss` 與 `launch` 參數。

### 二、你的後端要實作哪兩支端點
1. **`GET /auth/launch`（接住 EHR 啟動請求）**
   - 讀取 Query 參數：`iss`（FHIR Server 網址）與 `launch`（臨時代碼）。
   - 向 `{iss}/.well-known/smart-configuration` 發 `GET` 請求，取得 `authorization_endpoint` 與 `token_endpoint`。
   - 產生隨機 `state`（防 CSRF）存入 Session，並把瀏覽器 `302 Redirect` 到 `authorization_endpoint`，帶上：
     - `response_type=code`
     - `client_id`（沙盒測試可自訂，例如 `smart_clinical_app`）
     - `redirect_uri`（例如 `http://localhost:8000/auth/callback`）
     - `scope`：`launch openid fhirUser patient/Patient.r patient/Observation.rs patient/Condition.rs patient/MedicationRequest.rs`
     - `state`（剛剛產生的隨機值）
     - `aud`（填入 `iss` 的值）
     - `launch`（填入剛剛收到的 `launch` 值）
2. **`GET /auth/callback`（換取 Token 並建立登入狀態）**
   - 驗證回傳的 `state` 是否與 Session 相符。
   - 用收到的 `code` 向 `token_endpoint` 發 `POST` 請求換取 JSON 回應，裡面會包含：
     - `access_token`（用來打 FHIR API）
     - `patient`（目前看診病患的 ID）
     - `id_token`（可解出目前登入的醫師資訊 `fhirUser`）
   - 將 Token 與 `patient` ID 安全存入後端 Session / DB，最後導向你的前端摘要頁面（例如 `/summary`）。

> **觀念備忘：為什麼前面沒有傳明文的醫師 ID 與病患 ID？**  
> 在 `/auth/launch` 階段，EHR 只會把一次性號碼牌 `launch` 交給你的後端，你的後端不需要也不會在此時知道醫師或病患是誰；只要將 `launch` 原封不動交給醫院 Auth Provider，由醫院端自行對照。直到 `/auth/callback` 用 `code` 換完 Token 後，醫院才會在回傳的 `patient` 欄位與 `id_token`（`fhirUser`）中正式告知「病患是誰、醫師是誰」，後端再將其存入 `sessions` 表。

