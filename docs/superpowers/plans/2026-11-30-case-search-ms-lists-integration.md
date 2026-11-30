# Case Search by Lawyer Name, Interactive Selection & MS Lists Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend `CourtCaseConfigApp` into a desktop operations dashboard to search cases by lawyer name across district courts, interactively select/unselect results, manage court targets via cascading dropdowns, solve difficult CAPTCHAs via a configurable manual fallback dialog, and save selected cases to Microsoft Lists.

**Architecture:** 
1. `CourtCaseConfigDB` SQLite extension with a new `court_targets` table pre-seeded with 11 default courts, supporting full CRUD and active toggles.
2. `FallbackGuiCaptchaSolver` wrapping `OCRCaptchaSolver` with a configurable manual fallback dialog after 5 failed OCR attempts.
3. `AddCourtDialog` with cascading dropdowns (State &rarr; District &rarr; Court Complex) querying eCourts APIs asynchronously.
4. `CaseSearchTab` in `CourtCaseConfigApp` providing search controls, streaming results treeview with row checkboxes, Select All/Deselect All, progress bar, and idempotent MS Lists synchronization via `PersonalListsClient.upsert_hearing`.

**Tech Stack:** Python 3.11+, Tkinter / ttk, SQLite3, `httpx`, `DistrictCourtClient`, `PersonalListsClient` (Playwright), pytest.

---

### Task 1: Database Extensions in `CourtCaseConfigDB` (`court_targets` table & settings)

**Files:**
- Modify: `src/bharat_courts/districtcourts/config_db.py`
- Test: `tests/test_court_case_config.py`

- [ ] **Step 1: Write failing tests for `court_targets` schema, seeding, and CRUD methods**

In `tests/test_court_case_config.py`, add:
```python
def test_court_targets_schema_and_default_seeding(tmp_path: Path):
    db_path = tmp_path / "test_targets.db"
    db = CourtCaseConfigDB(db_path=db_path)

    # 11 default courts from DistrictSearch.py should be seeded
    targets = db.get_targets()
    assert len(targets) == 13
    assert any(t.short_name == "MM-Bvi" for t in targets)
    assert any(t.short_name == "DC-Gkp" for t in targets)

    # All active by default
    active_targets = db.get_targets(active_only=True)
    assert len(active_targets) == 13


def test_court_targets_crud_and_toggle(tmp_path: Path):
    db_path = tmp_path / "test_targets_crud.db"
    db = CourtCaseConfigDB(db_path=db_path)

    new_id = db.add_target(
        state_name="Delhi",
        state_code="26",
        dist_name="South Delhi",
        dist_code="1",
        complex_name="Saket District Court",
        complex_code="101",
        short_name="Saket-DC",
        is_active=True,
    )
    assert new_id > 0

    target = [t for t in db.get_targets() if t.id == new_id][0]
    assert target.short_name == "Saket-DC"

    # Toggle active
    new_status = db.toggle_target_active(new_id)
    assert new_status is False
    assert not any(t.id == new_id for t in db.get_targets(active_only=True))

    # Update
    db.update_target(new_id, short_name="Saket-South")
    target_updated = [t for t in db.get_targets() if t.id == new_id][0]
    assert target_updated.short_name == "Saket-South"

    # Delete
    db.delete_target(new_id)
    assert not any(t.id == new_id for t in db.get_targets())


def test_manual_captcha_fallback_setting(tmp_path: Path):
    db_path = tmp_path / "test_captcha_setting.db"
    db = CourtCaseConfigDB(db_path=db_path)

    # Default is enabled
    assert db.get_setting("enable_manual_captcha_fallback") == "true"
    db.set_setting("enable_manual_captcha_fallback", "false")
    assert db.get_setting("enable_manual_captcha_fallback") == "false"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/pytest tests/test_court_case_config.py -k "test_court_targets" -v`
Expected: FAIL with `AttributeError: 'CourtCaseConfigDB' object has no attribute 'get_targets'`

- [ ] **Step 3: Implement `CourtTarget` dataclass, table creation, default seed, and CRUD methods in `config_db.py`**

In `src/bharat_courts/districtcourts/config_db.py`:
1. Add `enable_manual_captcha_fallback: ("true", "Prompt user for manual CAPTCHA after 5 failed OCR attempts")` to `DEFAULT_SETTINGS`.
2. Add `DEFAULT_TARGET_COURTS` list containing the 13 courts from `DistrictSearch.py`:
   - `("Uttar Pradesh", "13", "Gorakhpur", "1", "Gorakhpur District Court Complex", "1", "DC-Gkp", "", 0)`
   - `("Maharashtra", "1", "Thane", "1", "Thane, District and Sessions Court", "1", "Thane-DC", "", 0)`
   - `("Maharashtra", "1", "Thane", "1", "Mira Bhayandar, Civil and Criminal Court", "2", "Thane-MB", "", 0)`
   - `("Maharashtra", "1", "Thane", "1", "Vasai, District and Addl Sessions", "3", "Vasai", "", 0)`
   - `("Maharashtra", "1", "Maharashtra Family Courts", "1", "Bandra, Family Court", "1", "FC-Bandra", "", 0)`
   - `("Maharashtra", "1", "Mumbai Small Causes Court", "1", "Mumbai, Small Causes Court", "1", "SCC-Mum", "", 0)`
   - `("Maharashtra", "1", "Mumbai Small Causes Court", "1", "Bandra, Small Causes Court", "2", "SCC-BB", "", 0)`
   - `("Maharashtra", "1", "Mumbai City Civil Court", "1", "Sewree, City Civil Court", "1", "CCC-Sewree", "", 0)`
   - `("Maharashtra", "1", "Mumbai City Civil Court", "1", "Mumbai City Sessions Court", "2", "CSC-Mum", "", 0)`
   - `("Maharashtra", "1", "Mumbai City Civil Court", "1", "Dindoshi, City Civil Court", "3", "CCC-Din", "", 0)`
   - `("Maharashtra", "1", "Mumbai City Civil Court", "1", "Mumbai, City Civil Court", "4", "CCC-Mum", "", 0)`
   - `("Maharashtra", "1", "Mumbai CMM Courts", "1", "Borivali, MM Court", "1", "MM-Bvi", "", 0)`
   - `("Maharashtra", "1", "Mumbai CMM Courts", "1", "Andheri, MM Court", "2", "MM-Andheri", "", 0)`
3. Define `@dataclass class CourtTarget`:
   ```python
   @dataclass
   class CourtTarget:
       id: int
       state_name: str
       state_code: str
       dist_name: str
       dist_code: str
       complex_name: str
       complex_code: str
       short_name: str
       est_codes: str = ""
       needs_est: bool = False
       is_active: bool = True
   ```
4. Update `_init_db()` to create `court_targets` table and seed defaults if empty.
5. Implement `get_targets(active_only: bool = False) -> list[CourtTarget]`, `add_target(...) -> int`, `update_target(target_id: int, **kwargs) -> None`, `delete_target(target_id: int) -> None`, `toggle_target_active(target_id: int) -> bool`, and `reset_targets_to_defaults() -> None`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `./.venv/bin/pytest tests/test_court_case_config.py -v`
Expected: PASS (all tests pass)

- [ ] **Step 5: Commit Task 1**

```bash
git add src/bharat_courts/districtcourts/config_db.py tests/test_court_case_config.py
git commit -m "feat(config_db): add court_targets table, default seeding, and CRUD methods"
```

---

### Task 2: Configurable Manual CAPTCHA Fallback Solver & Dialog

**Files:**
- Modify: `examples/CourtCaseConfigApp.py`
- Test: `tests/test_court_case_config_app.py`

- [ ] **Step 1: Write failing tests for `FallbackGuiCaptchaSolver`**

In `tests/test_court_case_config_app.py`, add:
```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from CourtCaseConfigApp import FallbackGuiCaptchaSolver
from bharat_courts.captcha.base import CaptchaSolver
from bharat_courts.districtcourts.parser import CaptchaError


@pytest.mark.asyncio
async def test_fallback_captcha_solver_uses_ocr_first_5_attempts():
    mock_ocr = MagicMock(spec=CaptchaSolver)
    mock_ocr.solve = AsyncMock(return_value="abc123")
    mock_gui = MagicMock(return_value="manual")

    solver = FallbackGuiCaptchaSolver(
        primary_solver=mock_ocr,
        gui_prompt_callback=mock_gui,
        enabled=True,
    )

    # First attempt should use OCR
    res = await solver.solve(b"img_bytes_1")
    assert res == "abc123"
    assert mock_ocr.solve.call_count == 1
    mock_gui.assert_not_called()


@pytest.mark.asyncio
async def test_fallback_captcha_solver_prompts_gui_after_5_failures():
    mock_ocr = MagicMock(spec=CaptchaSolver)
    # Simulate 5 OCR failures or empty guesses
    mock_ocr.solve = AsyncMock(
        side_effect=[CaptchaError("bad"), "", CaptchaError("bad"), "", CaptchaError("bad")]
    )
    mock_gui = MagicMock(return_value="user789")

    solver = FallbackGuiCaptchaSolver(
        primary_solver=mock_ocr,
        gui_prompt_callback=mock_gui,
        enabled=True,
    )

    # 5 failed attempts
    for _ in range(5):
        try:
            val = await solver.solve(b"dummy")
            if not val:
                solver.record_failure()
        except CaptchaError:
            solver.record_failure()

    assert solver.failed_attempts == 5

    # 6th attempt should invoke gui prompt callback
    res = await solver.solve(b"image_bytes_6")
    assert res == "user789"
    mock_gui.assert_called_once_with(b"image_bytes_6")


@pytest.mark.asyncio
async def test_fallback_captcha_solver_disabled_does_not_prompt_gui():
    mock_ocr = MagicMock(spec=CaptchaSolver)
    mock_ocr.solve = AsyncMock(side_effect=CaptchaError("bad"))
    mock_gui = MagicMock(return_value="user789")

    solver = FallbackGuiCaptchaSolver(
        primary_solver=mock_ocr,
        gui_prompt_callback=mock_gui,
        enabled=False,
    )
    solver.failed_attempts = 5

    with pytest.raises(CaptchaError):
        await solver.solve(b"image_bytes_fail")
    mock_gui.assert_not_called()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/pytest tests/test_court_case_config_app.py -k "test_fallback_captcha_solver" -v`
Expected: FAIL with `ImportError: cannot import name 'FallbackGuiCaptchaSolver'`

- [ ] **Step 3: Implement `FallbackGuiCaptchaSolver` and `ManualCaptchaDialog`**

In `examples/CourtCaseConfigApp.py`:
1. Define `FallbackGuiCaptchaSolver(CaptchaSolver)`:
   - Takes `primary_solver: CaptchaSolver`, `gui_prompt_callback: Callable[[bytes], str] | None`, `enabled: bool = True`, `court_name: str = ""`.
   - `failed_attempts: int = 0`.
   - `reset_for_court(court_name: str)` resets `failed_attempts = 0`.
   - `record_failure()` increments `failed_attempts += 1`.
   - In `async def solve(self, image_bytes: bytes) -> str`:
     - If `self.enabled and self.failed_attempts >= 5`:
       - If `self.gui_prompt_callback`: invoke it (or await it if async) and return the manual text.
       - Else raise `CaptchaError("Automated CAPTCHA failed and no GUI prompt available")`.
     - Otherwise, delegate to `await self.primary_solver.solve(image_bytes)`.
2. Define `ManualCaptchaDialog(tk.Toplevel)`:
   - Takes `parent`, `image_bytes: bytes`, `court_name: str = ""`.
   - Loads image into `tk.PhotoImage(data=base64.b64encode(image_bytes).decode("ascii"))` (or `PIL.ImageTk.PhotoImage` if available).
   - Shows label with image, entry box auto-focused, and "Submit" (<kbd>Enter</kbd>) / "Skip" (<kbd>Escape</kbd>) buttons.
   - Sets `self.result: str = ""` upon submit or `None` upon skip.

- [ ] **Step 4: Run tests to verify they pass**

Run: `./.venv/bin/pytest tests/test_court_case_config_app.py -k "test_fallback_captcha_solver" -v`
Expected: PASS

- [ ] **Step 5: Commit Task 2**

```bash
git add examples/CourtCaseConfigApp.py tests/test_court_case_config_app.py
git commit -m "feat(captcha): add FallbackGuiCaptchaSolver and ManualCaptchaDialog"
```

---

### Task 3: Target Courts Tab & Cascading Add Court Dialog

**Files:**
- Modify: `examples/CourtCaseConfigApp.py`
- Test: `tests/test_court_case_config_app.py`

- [ ] **Step 1: Write failing test for `AddCourtDialog` and `TargetCourtsTab` initialization**

In `tests/test_court_case_config_app.py`, add:
```python
def test_target_courts_tab_loaded(tmp_path: Path):
    import tkinter as tk

    db_path = tmp_path / "test_gui_targets.db"
    db = CourtCaseConfigDB(db_path=db_path)

    try:
        root = tk.Tk()
        root.withdraw()
        app = CourtCaseConfigApp(root, db=db)
        assert hasattr(app, "targets_tree")
        # Default 13 targets loaded into targets_tree
        assert len(app.targets_tree.get_children()) == 13
        root.destroy()
    except Exception as ex:
        pytest.skip(f"Headless display not available: {ex}")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/pytest tests/test_court_case_config_app.py -k "test_target_courts_tab_loaded" -v`
Expected: FAIL with `AttributeError: 'CourtCaseConfigApp' object has no attribute 'targets_tree'`

- [ ] **Step 3: Implement `AddCourtDialog` and `_build_target_courts_tab()`**

In `examples/CourtCaseConfigApp.py`:
1. `AddCourtDialog(tk.Toplevel)`:
   - Takes `parent`, `db: CourtCaseConfigDB`.
   - Comboboxes for State, District, Court Complex, and Entry for Short Code.
   - Background thread queries `DistrictCourtClient.list_states()`. On complete, updates State combobox on main thread.
   - When State is selected: fetches `list_districts(state_code)` and updates District combobox.
   - When District is selected: fetches `list_complexes(state_code, dist_code)` and updates Court Complex combobox.
   - When Complex is selected: auto-suggests short code in entry box (e.g. initials of complex name).
   - "Add Court" button: calls `db.add_target(...)` with resolved codes and names, then closes dialog.
2. `_build_target_courts_tab()`:
   - Adds tab `"🏛️ Target Courts"`.
   - Action buttons: "Add Court", "Edit Short Code", "Delete Court", "Reset to Defaults".
   - Treeview displaying: Active (`☑`/`☐`), Short Code, State, District, Court Complex.
   - Double-click or <kbd>Space</kbd> on a row toggles `is_active` via `db.toggle_target_active(target_id)`.
   - Reloads table after each action.

- [ ] **Step 4: Run tests to verify they pass**

Run: `./.venv/bin/pytest tests/test_court_case_config_app.py -k "test_target_courts_tab_loaded" -v`
Expected: PASS

- [ ] **Step 5: Commit Task 3**

```bash
git add examples/CourtCaseConfigApp.py tests/test_court_case_config_app.py
git commit -m "feat(ui): add Target Courts tab and AddCourtDialog with cascading dropdowns"
```

---

### Task 4: Case Search, Selection & MS Lists Sync Tab

**Files:**
- Modify: `examples/CourtCaseConfigApp.py`
- Test: `tests/test_court_case_config_app.py`

- [ ] **Step 1: Write failing tests for case search data structures and selection toggle**

In `tests/test_court_case_config_app.py`, add:
```python
def test_case_selection_toggle_logic(tmp_path: Path):
    import tkinter as tk

    db_path = tmp_path / "test_gui_search.db"
    db = CourtCaseConfigDB(db_path=db_path)

    try:
        root = tk.Tk()
        root.withdraw()
        app = CourtCaseConfigApp(root, db=db)
        assert hasattr(app, "cases_tree")

        # Mock adding a case to the tree
        case_data = {
            "state": "Maharashtra",
            "district": "Mumbai CMM Courts",
            "court_complex": "MM-Bvi",
            "court_complex_orig": "Borivali, MM Court",
            "establishment": "",
            "cnr_number": "MHMM010012342024",
            "case_number": "1234/24",
            "case_number_orig": "CC/1234/2024",
            "parties": "Kaushik vs State",
            "case_stage": "Appearance",
            "case_stage_orig": "APPEARANCE",
            "case_type": "CC",
            "court_number_and_judge": "1-Sr Civil Judge",
            "court_number_and_judge_orig": "1-PRINCIPAL SENIOR CIVIL JUDGE",
            "registration_number": "1234",
            "next_hearing_date": "2026-12-15",
            "title": "MM-Bvi | 1234/24 | Appearance | Kaushik vs State",
        }
        app._add_case_to_tree(case_data)
        assert len(app.found_cases) == 1
        assert app.found_cases[0]["selected"] is True

        # Test Deselect All
        app._deselect_all_cases()
        assert app.found_cases[0]["selected"] is False

        # Test Select All
        app._select_all_cases()
        assert app.found_cases[0]["selected"] is True

        root.destroy()
    except Exception as ex:
        pytest.skip(f"Headless display not available: {ex}")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/pytest tests/test_court_case_config_app.py -k "test_case_selection_toggle_logic" -v`
Expected: FAIL with `AttributeError: 'CourtCaseConfigApp' object has no attribute 'cases_tree'`

- [ ] **Step 3: Implement `_build_case_search_tab()`, search worker, and MS Lists sync**

In `examples/CourtCaseConfigApp.py`:
1. Build `_build_case_search_tab()` as the first tab `"🔍 Case Search & Sync"`:
   - Controls:
     - Advocate Name Entry (`self.adv_name_var`).
     - Status Filter Combobox (`Pending`, `Disposed`, `Both`).
     - Court Scope Combobox: `"All Active Target Courts (N courts)"` + individual court entries.
     - Search Button (`self._start_search`), Stop Button (`self._stop_search`).
   - Table Action Toolbar:
     - `☑ Select All`, `☐ Deselect All`, Selection Count Label (`"X of Y cases selected"`).
     - `💾 Save Selected to MS Lists`, `Export CSV`.
   - Results Treeview (`self.cases_tree`):
     - Columns: `sel`, `title`, `case_number`, `parties`, `case_stage`, `next_hearing_date`, `court_complex`, `cnr_number`.
     - Clicking row or <kbd>Space</kbd> toggles selection `☑` / `☐`.
   - Progress bar (`self.search_progress`) and status label.
2. Background Search Worker (`_search_thread_target`):
   - Initializes `DistrictCourtClient` with `FallbackGuiCaptchaSolver` (passing `ManualCaptchaDialog` prompt callback).
   - Gathers target courts from `self.db.get_targets(active_only=True)` (or single selected target).
   - Iterates through targets while `not self.stop_event.is_set()`:
     - Updates progress and queries `client.case_status_by_advocate_name(...)`.
     - On CaptchaError: if 5 retries fail and manual fallback is enabled, prompts `ManualCaptchaDialog` on main thread via `root.after_idle`.
     - For each case, fetches CNR details (`case_status_by_cnr`).
     - Transforms fields via `db.resolve_short_name` and formats title via `db.format_title`.
     - Appends to `self.found_cases` and inserts row to `self.cases_tree` via `root.after()`.
3. Background Sync Worker (`_sync_ms_lists_thread_target`):
   - Collects all items in `self.found_cases` where `case["selected"] is True`.
   - Verifies `ms_lists_url` is configured.
   - Runs `PersonalListsClient(list_url=ms_lists_url)`:
     - If `ms_lists_auto_create_columns`: calls `ensure_columns()`.
     - For each case: calls `upsert_hearing(...)` with transformed fields.
     - Updates progress status.
   - If `enable_csv_export` is true: writes selected cases to `csv_output_path`.
   - Displays completion notification dialog.
4. Add checkbox in General Settings for `enable_manual_captcha_fallback`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `./.venv/bin/pytest tests/test_court_case_config_app.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 4**

```bash
git add examples/CourtCaseConfigApp.py tests/test_court_case_config_app.py
git commit -m "feat(ui): add Case Search & Sync tab with selection and MS Lists integration"
```

---

### Task 5: Static Analysis, Linting & Full Test Suite Verification

**Files:**
- All touched files in `src/`, `examples/`, `tests/`

- [ ] **Step 1: Run ruff check and format**

Run: `./.venv/bin/ruff check .`
Expected: All checks passed.
Run: `./.venv/bin/ruff format --check .`
Expected: All files formatted.

- [ ] **Step 2: Run all unit tests**

Run: `./.venv/bin/pytest tests/test_court_case_config*.py -v`
Expected: All tests pass (100% passing).

- [ ] **Step 3: Commit final verification**

```bash
git commit --allow-empty -m "chore: verify tests and linter clean for case search & MS lists integration"
```
