# Design Document: Case Search by Lawyer Name, Interactive Selection & Microsoft Lists Integration

**Date:** 2026-11-30  
**Status:** Approved  
**Author:** AI Assistant & akaushik  
**Target File:** `examples/CourtCaseConfigApp.py`, `src/bharat_courts/districtcourts/config_db.py`, `tests/`  

---

## 1. Overview & Goals

The `CourtCaseConfigApp` currently functions as a configuration manager for short-name rules, title formatting, CSV export flags, and Microsoft Lists connection settings. 

This enhancement upgrades `CourtCaseConfigApp` into a complete end-to-end desktop operations dashboard allowing legal professionals to:
1. **Search Court Cases by Lawyer / Advocate Name:**
   - Scan court complexes across districts and states for an advocate's pending/disposed cases via `DistrictCourtClient`.
2. **Interactive Selection & Review:**
   - View found cases in a structured table displaying rule-transformed titles, case numbers, parties, stage, hearing dates, and court complexes.
   - Toggle selection individually or use "Select All" / "Deselect All".
3. **Save Selected Cases to Microsoft Lists:**
   - Synchronize selected cases to personal Microsoft Lists using `PersonalListsClient.upsert_hearing(...)`.
   - Auto-provision missing columns in the target list if configured.
   - Dual-export to CSV when CSV export is enabled.
4. **Target Courts Manager with Cascading Dropdowns:**
   - Manage target courts in an SQLite database table (`court_targets`).
   - Add new courts using live cascading dropdowns (State &rarr; District &rarr; Court Complex) directly querying eCourts APIs, assigning custom short codes.
   - Toggle courts active/inactive for batch scanning or search a single court complex on demand.
5. **Configurable Manual CAPTCHA Fallback:**
   - Use automated OCR (`OCRCaptchaSolver`) for up to 5 attempts.
   - If 5 attempts fail and manual fallback is enabled in Settings, display a Tkinter modal dialog showing the CAPTCHA image with an input box to solve it manually, or skip the court if disabled.

---

## 2. Architecture & System Components

```
+---------------------------------------------------------------------------------------------------+
|                                      CourtCaseConfigApp (Tkinter)                                 |
+---------------------------------------------------------------------------------------------------+
|  [Tabs]                                                                                           |
|  1. 🔍 Case Search & Sync  |  2. 🏛️ Target Courts  |  3. General Settings  |  4. Field Rules Tabs  |
+---------------------------------------------------------------------------------------------------+
                               |                               |                        |
                               v                               v                        v
                 +---------------------------+   +---------------------------+   +-------------------+
                 |    Search & Sync Worker   |   |   Court Hierarchy Loader  |   | CourtCaseConfigDB |
                 | (Background Thread/async) |   |    (Cascading Dialog)     |   |    (SQLite DB)    |
                 +---------------------------+   +---------------------------+   +-------------------+
                               |                               |                        |
                 +-------------+-------------+                 |                        |
                 |                           |                 |                        |
                 v                           v                 v                        |
     +-----------------------+   +-----------------------+     |                        |
     |  DistrictCourtClient  |   |  PersonalListsClient  |     |                        |
     | (eCourts Scraper/API) |   |  (Playwright Browser) |     |                        |
     +-----------------------+   +-----------------------+     |                        |
                 |                                             |                        |
                 v                                             v                        v
        +------------------+                        +--------------------+    +-------------------+
        | Fallback Captcha |                        |   eCourts Portal   |    | court_targets     |
        |  (OCR + Dialog)  |                        | (States/Dist/Comp) |    | court_case_config |
        +------------------+                        +--------------------+    | court_case_rules  |
                                                                              +-------------------+
```

---

## 3. Database Schema Extensions (`CourtCaseConfigDB`)

### 3.1 New Table: `court_targets`
Stores configured court complexes for batch or targeted searches:
```sql
CREATE TABLE IF NOT EXISTS court_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    state_name TEXT NOT NULL,
    state_code TEXT NOT NULL,
    dist_name TEXT NOT NULL,
    dist_code TEXT NOT NULL,
    complex_name TEXT NOT NULL,
    complex_code TEXT NOT NULL,
    short_name TEXT NOT NULL,
    est_codes TEXT DEFAULT '',          -- comma-separated establishment codes
    needs_est INTEGER DEFAULT 0,        -- 1 if complex requires establishment codes
    is_active INTEGER DEFAULT 1,        -- 1 = included in batch scan, 0 = excluded
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### 3.2 Default Seed Data
If `court_targets` is empty on initialization, seed the 11 verified courts from `DistrictSearch.py`:
- `Uttar Pradesh - Gorakhpur - Gorakhpur District Court Complex` (`DC-Gkp`)
- `Maharashtra - Thane - Thane, District and Sessions Court` (`Thane-DC`)
- `Maharashtra - Thane - Mira Bhayandar, Civil and Criminal Court` (`Thane-MB`)
- `Maharashtra - Thane - Vasai, District and Addl Sessions` (`Vasai`)
- `Maharashtra - Maharashtra Family Courts - Bandra, Family Court` (`FC-Bandra`)
- `Maharashtra - Mumbai Small Causes Court - Mumbai, Small Causes Court` (`SCC-Mum`)
- `Maharashtra - Mumbai Small Causes Court - Bandra, Small Causes Court` (`SCC-BB`)
- `Maharashtra - Mumbai City Civil Court - Sewree, City Civil Court` (`CCC-Sewree`)
- `Maharashtra - Mumbai City Civil Court - Mumbai City Sessions Court` (`CSC-Mum`)
- `Maharashtra - Mumbai City Civil Court - Dindoshi, City Civil Court` (`CCC-Din`)
- `Maharashtra - Mumbai City Civil Court - Mumbai, City Civil Court` (`CCC-Mum`)
- `Maharashtra - Mumbai CMM Courts - Borivali, MM Court` (`MM-Bvi`)
- `Maharashtra - Mumbai CMM Courts - Andheri, MM Court` (`MM-Andheri`)

### 3.3 New Settings Keys
In `court_case_config`:
- `enable_manual_captcha_fallback`: `"true"` (default: `"true"`).
- `last_advocate_name`: `"Kaushik and Co"` (persists the last searched advocate name).
- `search_status_filter`: `"Pending"` (default: `"Pending"`, options: `"Pending"`, `"Disposed"`, `"Both"`).

### 3.4 DB Methods to Add in `CourtCaseConfigDB`:
- `get_targets(active_only: bool = False) -> list[CourtTarget]`
- `add_target(state_name, state_code, dist_name, dist_code, complex_name, complex_code, short_name, est_codes="", needs_est=False, is_active=True) -> int`
- `update_target(target_id: int, **kwargs) -> None`
- `delete_target(target_id: int) -> None`
- `toggle_target_active(target_id: int) -> bool`
- `reset_targets_to_defaults() -> None`

---

## 4. Target Courts Manager & Add Court Dialog

### 4.1 Target Courts Tab (`🏛️ Target Courts`)
- **Toolbar:** `➕ Add Court`, `✏️ Edit`, `🗑️ Delete`, `🔄 Reset to Defaults`.
- **Treeview Columns:**
  - `Active` (`[X]` / `[ ]` toggleable via double-click or Space).
  - `Short Code` (e.g. `MM-Bvi`).
  - `State` (e.g. `Maharashtra`).
  - `District` (e.g. `Mumbai CMM Courts`).
  - `Court Complex` (e.g. `Borivali, MM Court`).
  - `Establishments` (summary count or codes).

### 4.2 Add Court Dialog (`AddCourtDialog`)
Modal window with cascading dropdowns:
1. **State Dropdown:** Loaded via `DistrictCourtClient.list_states()`.
2. **District Dropdown:** Populated dynamically when state is selected via `DistrictCourtClient.list_districts(state_code)`.
3. **Court Complex Dropdown:** Populated dynamically when district is selected via `DistrictCourtClient.list_complexes(state_code, dist_code)`.
   - Uses `parse_complex_value()` to extract `complex_code`, `est_codes`, and `needs_est`.
   - If `needs_est` and `est_codes` are not embedded, fetches establishments via `DistrictCourtClient.list_establishments(...)`.
4. **Short Name Entry:** User inputs short tag (e.g., `MM-Bvi`). Default suggestion is generated from complex initials if left blank.
5. **Thread Safety:** Network calls for dropdown lists run asynchronously on background threads; UI dropdowns populate via `root.after()`.

---

## 5. Configurable Manual CAPTCHA Fallback

### 5.1 Architecture: `FallbackGuiCaptchaSolver`
Implements `CaptchaSolver`:
- Wraps an underlying `OCRCaptchaSolver`.
- Tracks attempt count per court query session.
- **Attempts 1 to 5:** Calls `OCRCaptchaSolver.solve(image_bytes)`.
- **Attempt 6 (or when 5 attempts fail):**
  - Checks if `enable_manual_captcha_fallback` is `"true"`.
  - If **disabled**: raises `CaptchaError` as normal to skip to the next court.
  - If **enabled**: displays `ManualCaptchaDialog` on the Tkinter main thread.

### 5.2 Manual CAPTCHA Dialog (`ManualCaptchaDialog`)
- **Visual Display:** Renders the Securimage CAPTCHA image using `tk.PhotoImage(data=base64_encoded_png)` or `ImageTk.PhotoImage`.
- **Court Context:** Mentions which court requires manual input (e.g., *"Automated recognition failed 5 times for Borivali, MM Court. Please enter code:"*).
- **Controls:**
  - Entry box auto-focused for typing text.
  - `Submit (Enter)`: Returns the user-typed code to the client.
  - `Skip Court (Escape)`: Cancels manual prompt and skips that court.

---

## 6. Case Search & Microsoft Lists Synchronization Tab

### 6.1 UI Layout & Search Controls
Located in tab 1: **"🔍 Case Search & Sync"**:
- **Advocate Name:** Entry box, pre-filled with last used name.
- **Status Filter:** Combobox with `Pending`, `Disposed`, `Both`.
- **Court Scope:** Combobox with:
  - `All Active Target Courts (N courts)` [Default]
  - Individual entries for each configured court: `<Complex Name> (<Short Code>)`
- **Buttons:**
  - `🔍 Search Cases` (Disabled while search is running)
  - `⏹ Stop` (Enabled while search is running)

### 6.2 Results Table
- **Columns:**
  - `Sel`: `☑` / `☐` checkbox.
  - `Title`: Generated via active `title_template` and rule resolution.
  - `Case Number`: Transformed case number (`case_number` rule).
  - `Parties`: Petitioner vs Respondent.
  - `Stage`: Transformed stage (`case_stage` rule).
  - `Next Hearing`: Next hearing date from CNR details.
  - `Court`: Short court name (`court_complex` rule or court target short code).
  - `CNR Number`: Full 16-character CNR.
- **Selection Toolbar:**
  - `☑ Select All`: Sets all rows to `☑`.
  - `☐ Deselect All`: Sets all rows to `☐`.
  - Selection Count: Label showing `X of Y cases selected`.
  - Click row or press <kbd>Space</kbd> to toggle individual row.

### 6.3 Background Search Execution
- Runs in `SearchWorkerThread` via `asyncio.run()`.
- Iterates over resolved targets:
  - Checks `threading.Event` stop flag before each court.
  - Calls `client.case_status_by_advocate_name(...)`.
  - For each found case, queries `client.case_status_by_cnr(c.cnr_number)` for stage, judge, and hearing date.
  - Applies short-name rules and generates `title`.
  - Posts newly discovered cases immediately to the Treeview via `root.after()`.
  - Updates progress bar (`ttk.Progressbar`) and status label (`Scanning court 4/11: Borivali MM Court... Found 2 cases`).

### 6.4 Save Selected to Microsoft Lists
- Triggered by **"💾 Save Selected to MS Lists"**:
- Validates that at least 1 case is selected and `ms_lists_url` is configured in Settings.
- Runs in `SyncWorkerThread`:
  - Connects using `PersonalListsClient(list_url=ms_lists_url)`.
  - If `ms_lists_auto_create_columns` is enabled, calls `client.ensure_columns()`.
  - For each selected case, calls `client.upsert_hearing(...)` passing:
    - `cnr`, `case_no`, `parties`, `next_hearing_date`, `court_name`, `title`, `case_stage`, `case_type`, `court_number_and_judge`, `registration_number`, `state`, `district`, `establishment`.
  - If `enable_csv_export` is enabled in Settings, also saves selected cases to `csv_output_path`.
  - Reports live sync progress: `Saving 3/5 to MS Lists: Updated item #...`.
  - Displays summary messagebox on completion.

---

## 7. Error Handling & Edge Cases

1. **No Target Courts Selected:** If user chooses "All Active Target Courts" but all courts are toggled inactive, display warning prompting user to activate at least one court.
2. **Missing MS Lists URL:** If user clicks "Save Selected to MS Lists" without a configured URL, prompt with dialog offering to jump to General Settings.
3. **Network / Outage During Scan:** If eCourts returns 502/timeout on an individual court, log warning in status bar and continue with remaining courts.
4. **Early Termination (Stop):** When user clicks Stop, worker safely exits loop after current court finishes, preserving all cases collected so far in the table.
5. **Headless / Display Fallback in Tests:** All GUI components must instantiate cleanly with Tkinter root, and backend models/workers must be testable without requiring a live display server.

---

## 8. Verification & Testing Strategy

1. **Unit Tests for DB Schema (`tests/test_court_case_config.py`):**
   - Test `court_targets` table creation and default seeding (11 targets).
   - Test CRUD operations on court targets: `add_target`, `get_targets`, `update_target`, `delete_target`, `toggle_target_active`.
   - Test new configuration key `enable_manual_captcha_fallback`.
2. **Unit Tests for App Logic & UI (`tests/test_court_case_config_app.py`):**
   - Test headless instantiation of `CourtCaseConfigApp` with all tabs present (`Case Search & Sync`, `Target Courts`, `General Settings`, `Field Rules`).
   - Test case selection logic (Select All, Deselect All, toggle selection).
   - Test `FallbackGuiCaptchaSolver` under automated mode and manual fallback mode (with mock callback).
   - Test MS Lists save trigger with mocked `PersonalListsClient`.
3. **Static Analysis & Linting:**
   - Run `ruff check .` and `ruff format --check .` to ensure zero lint errors.
   - Run `pytest tests/test_court_case_config*.py` to verify all tests pass.
