from pathlib import Path

import pytest

from bharat_courts.districtcourts.config_db import CourtCaseConfigDB


@pytest.fixture
def temp_db(tmp_path: Path):
    db_file = tmp_path / "test_court_case_config.db"
    return CourtCaseConfigDB(db_path=str(db_file))


def test_init_creates_tables_and_seeds_defaults(temp_db: CourtCaseConfigDB):
    assert temp_db.get_setting("enable_csv_export") == "false"
    assert temp_db.get_setting("csv_output_path") == "found_cases.csv"
    assert (
        temp_db.get_setting("title_template")
        == "{court_complex} | {case_number} | {case_stage} | {parties}"
    )
    assert temp_db.get_setting("ms_lists_url") == ""
    assert temp_db.get_setting("ms_lists_auto_create_columns") == "true"


def test_get_and_set_settings(temp_db: CourtCaseConfigDB):
    temp_db.set_setting("enable_csv_export", "true")
    assert temp_db.get_setting("enable_csv_export") == "true"

    temp_db.set_setting("custom_key", "custom_val", description="Test custom key")
    assert temp_db.get_setting("custom_key") == "custom_val"

    all_settings = temp_db.list_settings()
    assert "enable_csv_export" in all_settings
    assert all_settings["enable_csv_export"] == "true"


def test_rules_crud_and_ordering(temp_db: CourtCaseConfigDB):
    rules_before = temp_db.get_rules("court_complex")
    assert len(rules_before) > 0

    rule_id = temp_db.add_rule(
        field_name="court_complex",
        pattern=r"(?i).*thane.*",
        replacement="Thane-DC",
        priority=5,
        is_regex=True,
        description="Thane court",
    )
    assert rule_id is not None

    rules_after = temp_db.get_rules("court_complex")
    assert rules_after[0].id == rule_id  # priority 5 is first
    assert rules_after[0].replacement == "Thane-DC"

    temp_db.update_rule(
        rule_id=rule_id,
        field_name="court_complex",
        pattern=r"(?i).*thane.*",
        replacement="Thane-Dist",
        priority=50,
        is_regex=True,
        description="Updated Thane court",
    )
    updated_rule = [r for r in temp_db.get_rules("court_complex") if r.id == rule_id][0]
    assert updated_rule.replacement == "Thane-Dist"
    assert updated_rule.priority == 50

    temp_db.delete_rule(rule_id)
    assert not any(r.id == rule_id for r in temp_db.get_rules("court_complex"))


def test_resolve_short_name_regex_and_fallback(temp_db: CourtCaseConfigDB):
    # Matches seeded Borivali rule
    short_comp = temp_db.resolve_short_name(
        "court_complex", "Maharashtra - Mumbai CMM Courts - Borivali, MM Court"
    )
    assert short_comp == "MM-Bvi"

    # Unmatched court complex falls back to original full string
    unmatched = "Karnataka - Bangalore - City Civil Court"
    fallback_res = temp_db.resolve_short_name("court_complex", unmatched)
    assert fallback_res == unmatched

    # Literal rule test
    temp_db.add_rule("case_number", "CC/123", "Short-123", priority=1, is_regex=False)
    assert temp_db.resolve_short_name("case_number", "Prefix CC/123 Suffix") == "Short-123"


def test_format_title_with_tokens_and_fallback(temp_db: CourtCaseConfigDB):
    case_data = {
        "court_complex": "Maharashtra - Mumbai CMM Courts - Borivali, MM Court",
        "case_number": "CC/456/2024",
        "case_stage": "HEARING ON CHARGE",
        "court_number_and_judge": "1-PRINCIPAL SENIOR CIVIL JUDGE",
        "parties": "State vs John Doe",
        "cnr_number": "MHMM010001232024",
    }

    # Using default template "{court_complex} | {case_number} | {case_stage} | {parties}"
    title = temp_db.format_title(case_data)
    assert title == "MM-Bvi | CC/456/2024 | Hearing | State vs John Doe"

    # Custom template testing both short and _orig tokens
    custom_tpl = "{court_complex} ({court_complex_orig}) - {case_number} - {parties}"
    custom_title = temp_db.format_title(case_data, template=custom_tpl)
    expected_custom = (
        "MM-Bvi (Maharashtra - Mumbai CMM Courts - Borivali, MM Court) "
        "- CC/456/2024 - State vs John Doe"
    )
    assert custom_title == expected_custom

    # Missing tokens do not crash
    missing_tpl = "{court_complex} | {non_existent_token} | {parties}"
    safe_title = temp_db.format_title(case_data, template=missing_tpl)
    assert safe_title == "MM-Bvi |  | State vs John Doe"


def test_court_targets_schema_and_default_seeding(tmp_path: Path):
    db_path = tmp_path / "test_targets.db"
    db = CourtCaseConfigDB(db_path=db_path)

    # 13 default courts from DistrictSearch.py should be seeded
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
