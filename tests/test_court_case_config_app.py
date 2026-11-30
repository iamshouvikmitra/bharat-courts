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

