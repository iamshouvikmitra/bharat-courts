# DistrictSearch CSV Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Save all printed outputs of found cases in `examples/DistrictSearch.py` into a CSV file with the 8 specified fields (`cnr_number`, `case_number`, `parties`, `case_stage`, `case_type`, `court_number_and_judge`, `registration_number`, `next_hearing_date`).

**Architecture:** Add `CSV_OUTPUT_PATH`, `CSV_FIELDNAMES`, and `save_cases_to_csv()` helper function to `examples/DistrictSearch.py`. In `scan_resolved_courts()`, collect case records as they are discovered and write them out to the CSV file at completion. Verify with unit tests in `tests/test_district_search_resolver.py`.

**Tech Stack:** Python 3.11+, standard library `csv`, `pytest`, `pytest-asyncio`.

---

### Task 1: Add CSV Export Helper Functions and Constants to `DistrictSearch.py`

**Files:**
- Modify: `examples/DistrictSearch.py`
- Test: `tests/test_district_search_resolver.py`

- [ ] **Step 1: Write unit tests for `save_cases_to_csv` in `test_district_search_resolver.py`**

Add tests for saving rows to CSV, checking headers, data rows, and fallback formatting.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_district_search_resolver.py -k test_save_cases_to_csv`
Expected: FAIL (`ImportError: cannot import name 'save_cases_to_csv' from 'DistrictSearch'`)

- [ ] **Step 3: Implement `CSV_OUTPUT_PATH`, `CSV_FIELDNAMES`, and `save_cases_to_csv` in `DistrictSearch.py`**

Implement CSV helpers using standard library `csv.DictWriter`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_district_search_resolver.py -k test_save_cases_to_csv`
Expected: PASS

---

### Task 2: Integrate CSV Record Collection and Export in `scan_resolved_courts`

**Files:**
- Modify: `examples/DistrictSearch.py`
- Test: `tests/test_district_search_resolver.py`

- [ ] **Step 1: Write unit test in `test_district_search_resolver.py` for CSV export during `scan_resolved_courts`**

Test that calling `scan_resolved_courts` writes out the found case details into the CSV file with all 8 columns populated.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_district_search_resolver.py -k test_scan_resolved_courts_writes_csv`
Expected: FAIL (CSV file not created or rows missing)

- [ ] **Step 3: Update `scan_resolved_courts` in `DistrictSearch.py`**

Collect each found case record and write to `csv_path` (defaulting to `CSV_OUTPUT_PATH`). Ensure `parties` is formatted as `"{petitioner} vs {respondent}"`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_district_search_resolver.py -k test_scan_resolved_courts_writes_csv`
Expected: PASS

---

### Task 3: Regression Testing and Linting

**Files:**
- `examples/DistrictSearch.py`
- `tests/test_district_search_resolver.py`

- [ ] **Step 1: Run full pytest suite**

Run: `pytest`
Expected: 250+ tests passing.

- [ ] **Step 2: Run ruff check and formatting**

Run: `ruff check examples/DistrictSearch.py tests/test_district_search_resolver.py`
Run: `ruff format --check examples/DistrictSearch.py tests/test_district_search_resolver.py`
Expected: Clean lint and formatting.
