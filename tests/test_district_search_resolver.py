import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from bharat_courts.models import CaseDetail, CaseInfo

# Ensure examples is importable
examples_dir = str(Path(__file__).parent.parent / "examples")
if examples_dir not in sys.path:
    sys.path.insert(0, examples_dir)

from DistrictSearch import (  # noqa: E402
    COURT_TARGETS,
    CSV_FIELDNAMES,
    CSV_OUTPUT_PATH,
    ResolvedCourt,
    find_match,
    normalize,
    parse_target_line,
    resolve_court_targets,
    save_cases_to_csv,
    scan_resolved_courts,
)


def test_normalize():
    assert normalize("Thane, District and Sessions Court") == "thane district and sessions court"
    assert normalize("Civil & Criminal Court") == "civil and criminal court"
    assert normalize("  Mumbai - City   Civil  Court  ") == "mumbai city civil court"


def test_parse_target_line():
    state, dist, complex_name = parse_target_line(
        "Maharashtra - Thane - Thane, District and Sessions Court"
    )
    assert state == "Maharashtra"
    assert dist == "Thane"
    assert complex_name == "Thane, District and Sessions Court"

    # Malformed line
    assert parse_target_line("Invalid - Line") is None


def test_find_match_exact_and_containment():
    candidates = {
        "1037001@5@N": "Dindoshi, City Civil Court",
        "1037002@6@N": "Sewree, City Civil Court",
        "1037003@7@N": "Mumbai City Sessions Court",
    }
    # Exact normalized
    match = find_match("Dindoshi, City Civil Court", candidates)
    assert match == ("1037001@5@N", "Dindoshi, City Civil Court")

    # Punctuation/spacing variance
    match = find_match("Dindoshi City Civil Court", candidates)
    assert match == ("1037001@5@N", "Dindoshi, City Civil Court")

    # Containment match
    match = find_match("Dindoshi", candidates)
    assert match == ("1037001@5@N", "Dindoshi, City Civil Court")

    # No match
    assert find_match("Pune Cantonment Court", candidates) is None


@pytest.mark.asyncio
async def test_resolve_court_targets_success_and_failures():
    client = AsyncMock()
    # Mock states
    client.list_states.return_value = {"1": "Maharashtra", "2": "Delhi"}
    # Mock districts
    client.list_districts.side_effect = lambda state: (
        {"37": "Mumbai City Civil Court", "12": "Thane"} if state == "1" else {}
    )
    # Mock complexes
    client.list_complexes.side_effect = lambda state, dist: (
        {
            "1037001@5,6@Y": "Dindoshi, City Civil Court",
            "1037002@N": "Sewree, City Civil Court",
            "1037003@@Y": "Court Complex With Dynamic Est",
        }
        if dist == "37"
        else {"1012001@N": "Thane, District and Sessions Court"}
        if dist == "12"
        else {}
    )
    # Mock dynamic establishments
    client.list_establishments.return_value = {"20": "Establishment A", "21": "Establishment B"}

    targets = [
        "Maharashtra - Mumbai City Civil Court - Dindoshi, City Civil Court",
        "Maharashtra - Thane - Thane, District and Sessions Court",
        "Maharashtra - Mumbai City Civil Court - Court Complex With Dynamic Est",
        "Maharashtra - Unknown District - Some Court",
        "Unknown State - District - Some Court",
        "Maharashtra - Mumbai City Civil Court - Nonexistent Complex",
        "Malformed Line Without Dashes",
    ]

    resolved, unresolved = await resolve_court_targets(client, targets)

    # Check resolved
    assert len(resolved) == 3
    r1 = resolved[0]
    assert r1.state_code == "1"
    assert r1.dist_code == "37"
    assert r1.complex_code == "1037001"
    assert r1.est_codes == ["5", "6"]
    assert r1.needs_establishment is True

    r2 = resolved[1]
    assert r2.state_code == "1"
    assert r2.dist_code == "12"
    assert r2.complex_code == "1012001"
    assert r2.est_codes == []
    assert r2.needs_establishment is False

    r3 = resolved[2]
    assert r3.state_code == "1"
    assert r3.dist_code == "37"
    assert r3.complex_code == "1037003"
    assert r3.est_codes == ["20", "21"]
    assert r3.needs_establishment is True
    client.list_establishments.assert_called_once_with("1", "37", "1037003")

    # Check unresolved
    assert len(unresolved) == 4
    assert unresolved[0].failure_level == "District"
    assert unresolved[0].attempted_query == "Unknown District"
    assert "Mumbai City Civil Court" in unresolved[0].available_options

    assert unresolved[1].failure_level == "State"
    assert unresolved[1].attempted_query == "Unknown State"

    assert unresolved[2].failure_level == "Court Complex"
    assert unresolved[2].attempted_query == "Nonexistent Complex"

    assert unresolved[3].failure_level == "Format Error"

    # Verify caching: list_states called once despite multiple targets
    assert client.list_states.call_count == 1
    # list_districts called once for state '1'
    assert client.list_districts.call_count == 1
    # list_complexes called once for (1, 37) and once for (1, 12)
    assert client.list_complexes.call_count == 2


@pytest.mark.asyncio
async def test_scan_resolved_courts_multiple_establishments(capsys):
    client = AsyncMock()
    lists_client = AsyncMock()

    mock_case_1 = MagicMock(spec=CaseInfo)
    mock_case_1.case_number = "CC/101/2024"
    mock_case_1.petitioner = "Ramesh Kumar"
    mock_case_1.respondent = "Suresh Sharma"
    mock_case_1.cnr_number = "MHDD010012342024"

    mock_case_2 = MagicMock(spec=CaseInfo)
    mock_case_2.case_number = "CC/202/2024"
    mock_case_2.petitioner = "Anita Roy"
    mock_case_2.respondent = "Vikas Roy"
    mock_case_2.cnr_number = "MHDD010056782024"

    # Return mock_case_1 for est "5", mock_case_2 for est "6"
    client.case_status_by_advocate_name.side_effect = lambda **kwargs: (
        [mock_case_1] if kwargs.get("est_code") == "5" else [mock_case_2]
    )

    mock_detail = MagicMock(spec=CaseDetail)
    mock_detail.next_hearing_date = "2026-12-15"
    mock_detail.case_stage = "PLAINTIFF EVIDENCE"
    mock_detail.case_type = "SPECIAL CIVIL SUIT"
    mock_detail.court_number_and_judge = "1-PRINCIPAL SENIOR CIVIL JUDGE"
    mock_detail.registration_number = "101/2024"
    client.case_status_by_cnr.return_value = mock_detail

    lists_client.upsert_hearing.return_value = "Created item"

    courts = [
        ResolvedCourt(
            raw_target="Maharashtra - Mumbai City Civil Court - Dindoshi, City Civil Court",
            state_name="Maharashtra",
            state_code="1",
            dist_name="Mumbai City Civil Court",
            dist_code="37",
            complex_name="Dindoshi, City Civil Court",
            complex_code="1037001",
            est_codes=["5", "6"],
            needs_establishment=True,
        )
    ]

    total_cases, scanned_count = await scan_resolved_courts(
        client=client,
        lists_client=lists_client,
        resolved_courts=courts,
        advocate_name="Kaushik and Co",
        status_filter="Pending",
        csv_path=None,
    )

    assert scanned_count == 1
    assert total_cases == 2
    assert client.case_status_by_advocate_name.call_count == 2
    client.case_status_by_advocate_name.assert_any_call(
        state_code="1",
        dist_code="37",
        court_complex_code="1037001",
        est_code="5",
        advocate_name="Kaushik and Co",
        status_filter="Pending",
    )
    client.case_status_by_advocate_name.assert_any_call(
        state_code="1",
        dist_code="37",
        court_complex_code="1037001",
        est_code="6",
        advocate_name="Kaushik and Co",
        status_filter="Pending",
    )
    assert lists_client.upsert_hearing.call_count == 2

    out = capsys.readouterr().out
    assert "Case Stage: PLAINTIFF EVIDENCE" in out
    assert "Case Type: SPECIAL CIVIL SUIT" in out
    assert "Court Number & Judge: 1-PRINCIPAL SENIOR CIVIL JUDGE" in out
    assert "Registration Number: 101/2024" in out


def test_court_targets_shortnames_defined():
    expected = {
        "Maharashtra - Thane - Thane, District and Sessions Court": "Thane-DC",
        "Maharashtra - Thane - Mira Bhayandar, Civil and Criminal Court": "Thane-MB",
        "Maharashtra - Thane - Vasai, District and Addl Sessions": "Vasai",
        "Maharashtra - Maharashtra Family Courts - Bandra, Family Court": "FC-Bandra",
        "Maharashtra - Mumbai Small Causes Court - Mumbai, Small Causes Court": "SCC-Mum",
        "Maharashtra - Mumbai Small Causes Court - Bandra, Small Causes Court": "SCC-BB",
        "Maharashtra - Mumbai City Civil Court - Sewree, City Civil Court": "CCC-Sewree",
        "Maharashtra - Mumbai City Civil Court - Mumbai City Sessions Court": "CSC-Mum",
        "Maharashtra - Mumbai City Civil Court - Dindoshi, City Civil Court": "CCC-Din",
        "Maharashtra - Mumbai City Civil Court - Mumbai, City Civil Court": "CCC-Mum",
        "Maharashtra - Mumbai CMM Courts - Borivali, MM Court": "MM-Bvi",
        "Maharashtra - Mumbai CMM Courts - Andheri, MM Court": "MM-Andheri",
    }
    for court, short in expected.items():
        assert COURT_TARGETS.get(court) == short


@pytest.mark.asyncio
async def test_resolve_court_targets_with_shortnames():
    client = AsyncMock()
    client.list_states.return_value = {"1": "Maharashtra"}
    client.list_districts.return_value = {"12": "Thane"}
    client.list_complexes.return_value = {"1012001@N": "Thane, District and Sessions Court"}

    # Dict target with shortname
    dict_targets = {
        "Maharashtra - Thane - Thane, District and Sessions Court": "Thane-DC",
    }
    resolved, unresolved = await resolve_court_targets(client, dict_targets)
    assert len(resolved) == 1
    assert resolved[0].short_name == "Thane-DC"
    assert resolved[0].complex_name == "Thane, District and Sessions Court"

    # String target with (ShortName) at end
    str_targets = [
        "Maharashtra - Thane - Thane, District and Sessions Court (Thane-DC)",
    ]
    resolved, unresolved = await resolve_court_targets(client, str_targets)
    assert len(resolved) == 1
    assert resolved[0].short_name == "Thane-DC"
    assert resolved[0].complex_name == "Thane, District and Sessions Court"


@pytest.mark.asyncio
async def test_scan_resolved_courts_uses_short_name_for_ms_lists(capsys):
    client = AsyncMock()
    lists_client = AsyncMock()

    mock_case = MagicMock(spec=CaseInfo)
    mock_case.case_number = "CC/101/2024"
    mock_case.petitioner = "A"
    mock_case.respondent = "B"
    mock_case.cnr_number = "MHDD010012342024"

    client.case_status_by_advocate_name.return_value = [mock_case]
    mock_detail = MagicMock(spec=CaseDetail)
    mock_detail.next_hearing_date = "2026-12-15"
    client.case_status_by_cnr.return_value = mock_detail

    court = ResolvedCourt(
        raw_target="Maharashtra - Mumbai City Civil Court - Dindoshi, City Civil Court",
        state_name="Maharashtra",
        state_code="1",
        dist_name="Mumbai City Civil Court",
        dist_code="37",
        complex_name="Dindoshi, City Civil Court",
        complex_code="1037001",
        est_codes=[],
        needs_establishment=False,
        short_name="CCC-Din",
    )

    await scan_resolved_courts(
        client=client,
        lists_client=lists_client,
        resolved_courts=[court],
        advocate_name="Kaushik and Co",
        status_filter="Pending",
        csv_path=None,
    )

    lists_client.upsert_hearing.assert_called_once()
    call_kwargs = lists_client.upsert_hearing.call_args[1]
    assert call_kwargs["cnr"] == "MHDD010012342024"
    assert call_kwargs["case_no"] == "CC/101/2024"
    assert call_kwargs["parties"] == "A vs B"
    assert call_kwargs["next_hearing_date"] == "2026-12-15"
    assert call_kwargs["court_name"] == "CCC-Din"
    assert "title" in call_kwargs

    out = capsys.readouterr().out
    assert "[CCC-Din] [MHDD010012342024]" in out
    assert "Court: CCC-Din" in out
    assert "Dindoshi, City Civil Court (CCC-Din)" in out


def test_save_cases_to_csv(tmp_path):
    import csv

    assert CSV_OUTPUT_PATH == "found_cases.csv"

    csv_file = tmp_path / "test_cases.csv"
    cases = [
        {
            "state": "Maharashtra",
            "district": "Mumbai City Civil Court",
            "court_complex": "Dindoshi, City Civil Court",
            "establishment": "5",
            "cnr_number": "MHDD010012342024",
            "case_number": "CC/101/2024",
            "parties": "Ramesh Kumar vs Suresh Sharma",
            "case_stage": "PLAINTIFF EVIDENCE",
            "case_type": "SPECIAL CIVIL SUIT",
            "court_number_and_judge": "1-PRINCIPAL SENIOR CIVIL JUDGE",
            "registration_number": "101/2024",
            "next_hearing_date": "2026-12-15",
        },
        {
            "state": "Maharashtra",
            "district": "Thane",
            "court_complex": "Thane, District and Sessions Court",
            "establishment": "",
            "cnr_number": "MHDD010056782024",
            "case_number": "CC/202/2024",
            "parties": "Anita Roy vs Vikas Roy",
            "case_stage": "Unknown",
            "case_type": "Unknown",
            "court_number_and_judge": "Unknown",
            "registration_number": "Unknown",
            "next_hearing_date": "Unknown",
        },
    ]

    save_cases_to_csv(cases, str(csv_file))

    assert csv_file.exists()
    with open(csv_file, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == CSV_FIELDNAMES
        rows = list(reader)

    assert len(rows) == 2
    assert rows[0]["state"] == "Maharashtra"
    assert rows[0]["district"] == "Mumbai City Civil Court"
    assert rows[0]["court_complex"] == "Dindoshi, City Civil Court"
    assert rows[0]["establishment"] == "5"
    assert rows[0]["cnr_number"] == "MHDD010012342024"
    assert rows[0]["case_number"] == "CC/101/2024"
    assert rows[0]["parties"] == "Ramesh Kumar vs Suresh Sharma"
    assert rows[0]["case_stage"] == "PLAINTIFF EVIDENCE"
    assert rows[0]["case_type"] == "SPECIAL CIVIL SUIT"
    assert rows[0]["court_number_and_judge"] == "1-PRINCIPAL SENIOR CIVIL JUDGE"
    assert rows[0]["registration_number"] == "101/2024"
    assert rows[0]["next_hearing_date"] == "2026-12-15"

    assert rows[1]["state"] == "Maharashtra"
    assert rows[1]["district"] == "Thane"
    assert rows[1]["court_complex"] == "Thane, District and Sessions Court"
    assert rows[1]["establishment"] == ""
    assert rows[1]["cnr_number"] == "MHDD010056782024"
    assert rows[1]["parties"] == "Anita Roy vs Vikas Roy"
    assert rows[1]["case_stage"] == "Unknown"


def test_save_cases_to_csv_empty(tmp_path):
    import csv

    csv_file = tmp_path / "empty_cases.csv"
    save_cases_to_csv([], str(csv_file))

    assert csv_file.exists()
    with open(csv_file, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == CSV_FIELDNAMES
        rows = list(reader)

    assert len(rows) == 0


@pytest.mark.asyncio
async def test_scan_resolved_courts_writes_csv(tmp_path, capsys):
    import csv

    client = AsyncMock()
    lists_client = AsyncMock()

    mock_case = MagicMock(spec=CaseInfo)
    mock_case.case_number = "CC/101/2024"
    mock_case.petitioner = "Ramesh Kumar"
    mock_case.respondent = "Suresh Sharma"
    mock_case.cnr_number = "MHDD010012342024"

    client.case_status_by_advocate_name.return_value = [mock_case]

    mock_detail = MagicMock(spec=CaseDetail)
    mock_detail.next_hearing_date = "2026-12-15"
    mock_detail.case_stage = "PLAINTIFF EVIDENCE"
    mock_detail.case_type = "SPECIAL CIVIL SUIT"
    mock_detail.court_number_and_judge = "1-PRINCIPAL SENIOR CIVIL JUDGE"
    mock_detail.registration_number = "101/2024"
    client.case_status_by_cnr.return_value = mock_detail

    court = ResolvedCourt(
        raw_target="Maharashtra - Mumbai City Civil Court - Dindoshi, City Civil Court",
        state_name="Maharashtra",
        state_code="1",
        dist_name="Mumbai City Civil Court",
        dist_code="37",
        complex_name="Dindoshi, City Civil Court",
        complex_code="1037001",
        est_codes=["5"],
        needs_establishment=True,
        short_name="CCC-Din",
    )

    csv_file = tmp_path / "output.csv"
    total_cases, scanned_count = await scan_resolved_courts(
        client=client,
        lists_client=lists_client,
        resolved_courts=[court],
        advocate_name="Kaushik and Co",
        status_filter="Pending",
        csv_path=str(csv_file),
    )

    assert total_cases == 1
    assert scanned_count == 1
    assert csv_file.exists()

    with open(csv_file, encoding="utf-8") as f:
        reader = list(csv.DictReader(f))

    assert len(reader) == 1
    assert reader[0]["state"] == "Maharashtra"
    assert reader[0]["district"] == "Mumbai City Civil Court"
    assert reader[0]["court_complex"] == "CCC-Din"
    assert reader[0]["court_complex_orig"] == "Dindoshi, City Civil Court"
    assert reader[0]["establishment"] == "5"
    assert reader[0]["cnr_number"] == "MHDD010012342024"
    assert reader[0]["case_number"] == "CC/101/2024"
    assert reader[0]["parties"] == "Ramesh Kumar vs Suresh Sharma"
    assert reader[0]["case_stage"] == "PLAINTIFF EVIDENCE"
    assert reader[0]["case_type"] == "SPECIAL CIVIL SUIT"
    assert reader[0]["court_number_and_judge"] == "1-Sr Civil Judge"
    assert reader[0]["court_number_and_judge_orig"] == "1-PRINCIPAL SENIOR CIVIL JUDGE"
    assert reader[0]["registration_number"] == "101/2024"
    assert reader[0]["next_hearing_date"] == "2026-12-15"
    assert reader[0]["title"] != ""

    out = capsys.readouterr().out
    assert f"Saved 1 case(s) to {csv_file}" in out


def test_save_cases_to_csv_with_title_and_short_names(tmp_path):
    import csv

    from DistrictSearch import CSV_FIELDNAMES, save_cases_to_csv

    assert "title" in CSV_FIELDNAMES
    assert "court_complex_orig" in CSV_FIELDNAMES
    assert "case_number_orig" in CSV_FIELDNAMES
    assert "case_stage_orig" in CSV_FIELDNAMES
    assert "court_number_and_judge_orig" in CSV_FIELDNAMES

    csv_file = tmp_path / "cases.csv"
    sample_cases = [
        {
            "title": "MM-Bvi | CC/101 | Hearing | A vs B",
            "state": "Maharashtra",
            "district": "Mumbai",
            "court_complex": "MM-Bvi",
            "court_complex_orig": "Maharashtra - Mumbai CMM Courts - Borivali, MM Court",
            "establishment": "1",
            "cnr_number": "MHMM01001",
            "case_number": "CC/101",
            "case_number_orig": "CC/101/2024",
            "parties": "A vs B",
            "case_stage": "Hearing",
            "case_stage_orig": "HEARING",
            "case_type": "CC",
            "court_number_and_judge": "1-Judge",
            "court_number_and_judge_orig": "1-PRINCIPAL JUDGE",
            "registration_number": "REG1",
            "next_hearing_date": "2026-12-01",
        }
    ]
    save_cases_to_csv(sample_cases, str(csv_file))

    with open(csv_file, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))
    assert len(reader) == 1
    assert reader[0]["title"] == "MM-Bvi | CC/101 | Hearing | A vs B"
    assert reader[0]["court_complex"] == "MM-Bvi"
    assert reader[0]["court_complex_orig"] == "Maharashtra - Mumbai CMM Courts - Borivali, MM Court"
