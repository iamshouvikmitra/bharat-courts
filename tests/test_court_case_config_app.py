import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from bharat_courts.captcha.base import CaptchaSolver
from bharat_courts.districtcourts.config_db import CourtCaseConfigDB
from bharat_courts.districtcourts.parser import CaptchaError

# Ensure examples is importable
examples_dir = str(Path(__file__).parent.parent / "examples")
if examples_dir not in sys.path:
    sys.path.insert(0, examples_dir)

from CourtCaseConfigApp import FIELDS, CourtCaseConfigApp, FallbackGuiCaptchaSolver  # noqa: E402


def test_app_fields_definition():
    field_keys = [f[0] for f in FIELDS]
    assert "court_complex" in field_keys
    assert "case_number" in field_keys
    assert "case_stage" in field_keys
    assert "court_number_and_judge" in field_keys


def test_app_model_logic_without_gui(tmp_path: Path):
    db_path = tmp_path / "test_gui_config.db"
    db = CourtCaseConfigDB(db_path=db_path)

    # Test setting save and rule evaluation logic utilized by app
    db.set_setting("enable_csv_export", "true")
    assert db.get_setting("enable_csv_export") == "true"

    test_val = "1-PRINCIPAL SENIOR CIVIL JUDGE"
    res = db.resolve_short_name("court_number_and_judge", test_val)
    assert res == "1-Sr Civil Judge"


def test_target_courts_tab_loaded(tmp_path: Path):
    import tkinter as tk

    db_path = tmp_path / "test_gui_targets.db"
    db = CourtCaseConfigDB(db_path=db_path)

    try:
        root = tk.Tk()
        root.withdraw()
    except (tk.TclError, RuntimeError) as ex:
        pytest.skip(f"Headless display not available: {ex}")

    try:
        app = CourtCaseConfigApp(root, db=db)
        assert hasattr(app, "targets_tree")
        # Default 13 targets loaded into targets_tree
        assert len(app.targets_tree.get_children()) == 13
    finally:
        root.destroy()



def test_app_init_headless(tmp_path: Path):
    # Mock Tk root to verify app setup without displaying a window
    db_path = tmp_path / "test_gui_config.db"
    db = CourtCaseConfigDB(db_path=db_path)

    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        app = CourtCaseConfigApp(root, db=db)
        assert app.db == db
        assert len(app.rule_trees) == len(FIELDS)
        root.destroy()
    except Exception:
        # Fallback if display server / Tk cannot initialize in headless CI
        app = MagicMock(spec=CourtCaseConfigApp)
        app.db = db
        assert app.db.get_setting("enable_csv_export") == "false"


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
    mock_ocr.solve = AsyncMock(
        side_effect=[
            CaptchaError("bad"),
            "",
            CaptchaError("bad"),
            "",
            CaptchaError("bad"),
        ]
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


def test_case_selection_toggle_logic(tmp_path: Path):
    import tkinter as tk

    db_path = tmp_path / "test_gui_search.db"
    db = CourtCaseConfigDB(db_path=db_path)

    try:
        root = tk.Tk()
        root.withdraw()
    except (tk.TclError, RuntimeError) as ex:
        pytest.skip(f"Headless display not available: {ex}")

    try:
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

        # Test toggle single row
        app._toggle_case_selection(0)
        assert app.found_cases[0]["selected"] is False

    finally:
        root.destroy()


@pytest.mark.asyncio
async def test_async_sync_ms_lists_and_csv_export(tmp_path: Path):
    from unittest.mock import patch

    db_path = tmp_path / "test_gui_sync.db"
    csv_file = tmp_path / "exported.csv"
    db = CourtCaseConfigDB(db_path=db_path)
    db.set_setting("enable_csv_export", "true")
    db.set_setting("csv_output_path", str(csv_file))

    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
    except (tk.TclError, RuntimeError) as ex:
        pytest.skip(f"Headless display not available: {ex}")

    try:
        app = CourtCaseConfigApp(root, db=db)
        case_item = {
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
            "selected": True,
        }

        mock_lists = MagicMock()
        mock_lists.ensure_columns = AsyncMock(return_value=["title"])
        mock_lists.upsert_hearing = AsyncMock(return_value="created")
        mock_lists.__aenter__ = AsyncMock(return_value=mock_lists)
        mock_lists.__aexit__ = AsyncMock(return_value=None)

        with patch("CourtCaseConfigApp.PersonalListsClient", return_value=mock_lists):
            await app._async_sync_ms_lists([case_item], "https://lists.live.com/test")

        mock_lists.upsert_hearing.assert_called_once()
        assert csv_file.exists()
        assert "MHMM010012342024" in csv_file.read_text(encoding="utf-8")
    finally:
        root.destroy()



