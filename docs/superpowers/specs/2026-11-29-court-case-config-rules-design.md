# Design Document: Court Case Rules, Configuration DB, Dynamic MS Lists & Tkinter UI

**Date:** 2026-11-29  
**Status:** Approved  
**Author:** AI Assistant & akaushik  

---

## 1. Overview & Goals

When scanning district court cases, users encounter verbose or inconsistent naming conventions across courts (e.g. lengthy court complex descriptions, verbose judge designations, varied case stage strings, or formatted case numbers). 

This design introduces:
1. **Portable SQLite Configuration Database (`court_case_config.db`):**
   - Centralized, portable storage for key-value settings (`court_case_config`) and regex transformation rules (`court_case_rules`).
2. **Regex & Literal Rule Engine:**
   - Evaluates short name rules in priority order for 4 key fields: `court_complex`, `case_number`, `case_stage`, and `court_number_and_judge`.
   - **Fallback:** If no rule matches, automatically falls back to the original full name.
3. **Title Template Engine:**
   - Allows users to define customizable title templates (e.g. `"{court_complex} | {case_number} | {case_stage} | {parties}"`), referencing both resolved short names and raw original values from case metadata.
4. **Flag-Based CSV Export:**
   - Controls CSV generation strictly via configuration (`enable_csv_export`), exporting all case attributes plus the generated `title` column.
5. **Microsoft Lists Auto-Provisioning & Sync:**
   - Stores the target Microsoft Lists URL in configuration (`ms_lists_url`).
   - Automatically detects missing columns in the Microsoft List (matching the CSV fields) and provisions them via the SharePoint REST API before upserting cases.
   - Synchronizes the formatted `title` to the primary `Title` field, and all case details into their respective columns.
6. **Cross-Platform Standalone Desktop UI (Tkinter/ttk):**
   - Zero-dependency desktop application compatible with macOS and Windows to visually inspect, edit, reorder, test regex rules, and preview the title template in real time.

---

## 2. SQLite Database Schema (`court_case_config.db`)

The SQLite database file defaults to `court_case_config.db` (overrideable via `COURT_CASE_CONFIG_DB` environment variable).

### 2.1 Table: `court_case_config`
Stores key-value settings for system behavior:
```sql
CREATE TABLE IF NOT EXISTS court_case_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    description TEXT
);
```

**Standard Configuration Keys & Defaults:**
| Key | Default Value | Description |
|---|---|---|
| `enable_csv_export` | `"false"` | Controls whether CSV file export is executed (`"true"` / `"false"`). |
| `csv_output_path` | `"found_cases.csv"` | Filepath for the CSV export. |
| `title_template` | `"{court_complex} | {case_number} | {case_stage} | {parties}"` | Template string for generating case titles. |
| `ms_lists_url` | `""` | Personal Microsoft Lists URL (`https://lists.live.com/?listId=...`). |
| `ms_lists_auto_create_columns` | `"true"` | When `"true"`, creates missing columns in the list before syncing. |

### 2.2 Table: `court_case_rules`
Stores transformation rules for short names:
```sql
CREATE TABLE IF NOT EXISTS court_case_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    field_name TEXT NOT NULL,        -- 'court_complex', 'case_number', 'case_stage', 'court_number_and_judge'
    pattern TEXT NOT NULL,           -- Regex or literal pattern
    replacement TEXT NOT NULL,       -- Replacement short name or regex substitution (\1, \2)
    priority INTEGER NOT NULL DEFAULT 100, -- Evaluation order: lower priority runs first
    is_regex INTEGER NOT NULL DEFAULT 1,   -- 1 = regex match/substitution, 0 = literal/substring match
    description TEXT                 -- Human-readable label or explanation
);

CREATE INDEX IF NOT EXISTS idx_court_case_rules_field_priority 
ON court_case_rules (field_name, priority ASC, id ASC);
```

---

## 3. Rule Engine & Short Name Resolution

### 3.1 Supported Transformation Fields
- `court_complex`: e.g. `"Maharashtra - Mumbai CMM Courts - Borivali, MM Court"` -> `"MM-Bvi"`
- `case_number`: e.g. `"CC/12345/2024"` -> `"12345/24"`
- `case_stage`: e.g. `"APPEARANCE (HEARING)"` -> `"Appearance"`
- `court_number_and_judge`: e.g. `"1-PRINCIPAL SENIOR CIVIL JUDGE & ADDL. CJM"` -> `"1-Sr Civil Judge"`

### 3.2 Evaluation Algorithm
For a given `field_name` and `original_value`:
1. If `original_value` is `None` or empty, return `""` (or `"Unknown"` if designated).
2. Fetch rules where `field_name == target_field` ordered by `priority ASC, id ASC`.
3. For each rule:
   - If `is_regex == 1`:
     - Compile pattern with `re.IGNORECASE`.
     - If `re.search(pattern, original_value)` matches:
       - Apply `re.sub(pattern, replacement, original_value).strip()`.
       - Return transformed short name immediately (first match wins).
   - If `is_regex == 0`:
     - If `pattern.lower()` is in `original_value.lower()`:
       - Return `replacement.strip()`.
4. **Fallback:** If no rule matches, return `original_value`.

---

## 4. Title Template Engine

### 4.1 Token Context
The template context provides both the transformed short names and the raw original values:

| Token Name | Content |
|---|---|
| `{court_complex}` | Short name for court complex (fallback: original) |
| `{court_complex_orig}` | Original raw court complex name |
| `{case_number}` | Short name for case number (fallback: original) |
| `{case_number_orig}` | Original raw case number |
| `{case_stage}` | Short name for case stage (fallback: original) |
| `{case_stage_orig}` | Original raw case stage |
| `{court_number_and_judge}` | Short name for judge/court (fallback: original) |
| `{court_number_and_judge_orig}` | Original raw judge/court description |
| `{parties}` | Formatted parties (`"Petitioner vs Respondent"`) |
| `{cnr_number}` | 16-character CNR number |
| `{case_type}` | Case type code/description |
| `{next_hearing_date}` | Next hearing date (YYYY-MM-DD or raw string) |
| `{state}` | State name |
| `{district}` | District name |
| `{establishment}` | Establishment code or name |
| `{registration_number}` | Case registration number |

### 4.2 Safe Formatting
Templates are formatted using Python's `string.Formatter` with missing keys resolved safely without throwing exceptions (defaulting to empty string).

---

## 5. CSV Export Architecture

- CSV export is governed by `enable_csv_export` in `court_case_config` (and command-line flag override).
- If `enable_csv_export == "false"`, CSV generation is completely bypassed.
- When enabled, the output CSV contains:
  ```python
  CSV_FIELDNAMES = [
      "title",  # Generated from title_template
      "state",
      "district",
      "court_complex",  # Short name (or original if none)
      "court_complex_orig",  # Full original court complex
      "establishment",
      "cnr_number",
      "case_number",  # Short name (or original if none)
      "case_number_orig",  # Full original case number
      "parties",
      "case_stage",  # Short name (or original if none)
      "case_stage_orig",  # Full original stage
      "case_type",
      "court_number_and_judge",  # Short name (or original if none)
      "court_number_and_judge_orig",
      "registration_number",
      "next_hearing_date",
  ]
  ```

---

## 6. Microsoft Lists Integration & Dynamic Column Creation

### 6.1 Column Provisioning Logic
Before syncing cases, `PersonalListsClient.ensure_columns(expected_fields)` inspects the target list fields:
1. Calls SharePoint REST endpoint: `GET {api_list}/Fields?$select=Title,InternalName,EntityPropertyName,TypeAsString`.
2. Compares existing fields against required fields:
   - `Title` (Standard built-in list column — mapped to templated `title`)
   - Text fields (`FieldTypeKind: 2`): `State`, `District`, `Court Complex`, `Establishment`, `CNR Number`, `Case Number`, `Parties`, `Case Stage`, `Case Type`, `Court Number and Judge`, `Registration Number`.
   - Date field (`FieldTypeKind: 4`, DateOnly): `Next Hearing Date`.
3. For any missing field:
   - Issues a `POST {api_list}/Fields` with JSON payload:
     ```json
     {
       "Title": "Case Stage",
       "FieldTypeKind": 2,
       "Required": false,
       "EnforceUniqueValues": false,
       "StaticName": "Case_x0020_Stage"
     }
     ```
   - For `Next Hearing Date`:
     ```json
     {
       "Title": "Next Hearing Date",
       "FieldTypeKind": 4,
       "DisplayFormat": 0
     }
     ```
4. Refreshes the internal field map so upserts immediately target the created columns.

### 6.2 Upsert Syncing
When updating or adding list items:
- Maps `title` -> `Title`
- Maps all available metadata fields to their SharePoint internal property names.
- Updates existing records if any value changed; inserts new items if CNR is not found.

---

## 7. Standalone Desktop UI (Tkinter/ttk)

A clean desktop application (`examples/CourtCaseConfigApp.py`) with native macOS and Windows styling:

### 7.1 Features
1. **Settings Tab:**
   - Checkbox for `enable_csv_export`.
   - Input for `csv_output_path`.
   - Input for `ms_lists_url`.
   - Checkbox for `ms_lists_auto_create_columns`.
   - Text entry for `title_template`.
   - "Insert Token" dropdown / helper buttons for available tokens (`{court_complex}`, `{case_number}`, etc.).
   - Live Title Preview panel: immediately shows how sample case data formats with the current template.
   - "Save Settings" button.

2. **Rules Manager Tabs:**
   - Notebook tabs for each field: **Court Complex**, **Case Number**, **Case Stage**, **Court Number & Judge**.
   - `ttk.Treeview` table displaying:
     - Priority, Pattern, Replacement, Regex (Yes/No), Description.
   - Operations:
     - **Add Rule / Edit Rule**: Modal dialog with inputs for pattern, replacement, regex toggle, priority, description.
     - **Delete Rule**: Removes selected rule.
     - **Move Up / Move Down**: Adjusts priority ordering.
   - **Live Rule Tester Panel:**
     - Input field for sample raw string (e.g. `1-PRINCIPAL SENIOR CIVIL JUDGE & ADDL. CJM`).
     - Real-time display showing which rule matched and the final transformed short name.

---

## 8. Testing Strategy

1. **Unit Tests (`tests/test_court_case_config.py`):**
   - SQLite initialization and default seeding.
   - Getting and setting config values.
   - Adding, updating, deleting, and prioritizing rules.
   - Regex transformations and literal fallback behavior.
   - Title templating with both complete and missing token contexts.
2. **MS Lists Column Provisioning Tests (`tests/test_ms_lists.py`):**
   - Mocking SharePoint `GET /Fields` and `POST /Fields`.
   - Verification that missing columns are created with correct `FieldTypeKind`.
   - Verification of upsert payload including all CSV fields and templated `Title`.
3. **District Search Integration Tests (`tests/test_district_search_resolver.py`):**
   - Verify CSV export is skipped when `enable_csv_export == "false"`.
   - Verify CSV export includes `title` and short names when `enable_csv_export == "true"`.
4. **UI Smoke Test:**
   - Headless/unit verification that the Tkinter application initializes its data model and handles rule callbacks without error.
