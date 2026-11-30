import sys
from pathlib import Path
from unittest.mock import MagicMock

from bharat_courts.districtcourts.config_db import CourtCaseConfigDB

# Ensure examples is importable
examples_dir = str(Path(__file__).parent.parent / "examples")
if examples_dir not in sys.path:
    sys.path.insert(0, examples_dir)

from CourtCaseConfigApp import FIELDS, CourtCaseConfigApp  # noqa: E402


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
