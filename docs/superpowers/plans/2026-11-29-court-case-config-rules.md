# Court Case Rules, Configuration DB, Dynamic MS Lists & Tkinter UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Provide an SQLite-backed rule engine for short-name resolution (court complex, case number, stage, judge) with title templating, flag-based CSV export, dynamic Microsoft Lists column creation & sync, and a standalone cross-platform Tkinter desktop app.

**Architecture:** 
- A dedicated SQLite database (`court_case_config.db`) storing settings in `court_case_config` and priority-ordered regex/literal rules in `court_case_rules`.
- A pure-Python `CourtCaseConfigDB` class managing configuration, rule matching with fallback to original values, and safe `{token}` title formatting.
- `PersonalListsClient` in `src/bharat_courts/integrations/ms_lists.py` enhanced with `ensure_columns()` to automatically provision missing SharePoint fields via REST API before syncing all case fields.
- `examples/DistrictSearch.py` updated to use the configuration DB for conditional CSV export, short name resolution, title templating, and MS Lists sync.
- A standalone `tkinter/ttk` application `examples/CourtCaseConfigApp.py` for desktop rule management and live preview on macOS & Windows.

**Tech Stack:** Python 3.11+, SQLite3 (`sqlite3`), `tkinter`/`ttk`, `re`, `csv`, `httpx`/SharePoint REST API, `pytest`.

---

### Task 1: Create `CourtCaseConfigDB` with SQLite Schema, Seeding & Settings CRUD

**Files:**
- Create: `src/bharat_courts/districtcourts/config_db.py`
- Test: `tests/test_court_case_config.py`

- [ ] **Step 1: Write the failing tests for schema creation, default seeding, and settings CRUD**

Create `tests/test_court_case_config.py`:
```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_court_case_config.py -v`  
Expected: FAIL with `ModuleNotFoundError: No module named 'bharat_courts.districtcourts.config_db'`

- [ ] **Step 3: Write implementation of `CourtCaseConfigDB` with settings management**

Create `src/bharat_courts/districtcourts/config_db.py`:
```python
"""SQLite-backed configuration and rule engine for court case transformations."""

from __future__ import annotations

import os
import re
import sqlite3
import string
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = os.getenv("COURT_CASE_CONFIG_DB", "court_case_config.db")

DEFAULT_SETTINGS = {
    "enable_csv_export": ("false", "Controls whether CSV export is generated (true/false)"),
    "csv_output_path": ("found_cases.csv", "Filepath for CSV export output"),
    "title_template": (
        "{court_complex} | {case_number} | {case_stage} | {parties}",
        "Template string for generating case titles",
    ),
    "ms_lists_url": ("", "Microsoft Lists URL for case syncing"),
    "ms_lists_auto_create_columns": (
        "true",
        "Whether to automatically create missing list columns before sync",
    ),
}

DEFAULT_RULES = [
    # (field_name, pattern, replacement, priority, is_regex, description)
    (
        "court_complex",
        r"(?i).*borivali.*",
        "MM-Bvi",
        10,
        1,
        "Borivali MM Court",
    ),
    (
        "court_complex",
        r"(?i).*andheri.*",
        "MM-Andheri",
        20,
        1,
        "Andheri MM Court",
    ),
    (
        "case_stage",
        r"(?i).*appearance.*",
        "Appearance",
        10,
        1,
        "Appearance stage",
    ),
    (
        "case_stage",
        r"(?i).*hearing.*",
        "Hearing",
        20,
        1,
        "Hearing stage",
    ),
    (
        "court_number_and_judge",
        r"(?i).*principal senior civil judge.*",
        "1-Sr Civil Judge",
        10,
        1,
        "Principal Sr Civil Judge",
    ),
]


@dataclass
class FieldRule:
    id: int | None
    field_name: str
    pattern: str
    replacement: str
    priority: int = 100
    is_regex: bool = True
    description: str = ""


class CourtCaseConfigDB:
    """Manages SQLite configuration and short-name resolution rules."""

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = str(db_path or DEFAULT_DB_PATH)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS court_case_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    description TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS court_case_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    field_name TEXT NOT NULL,
                    pattern TEXT NOT NULL,
                    replacement TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 100,
                    is_regex INTEGER NOT NULL DEFAULT 1,
                    description TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_court_case_rules_field_priority 
                ON court_case_rules (field_name, priority ASC, id ASC)
                """
            )

            # Seed default settings
            for key, (val, desc) in DEFAULT_SETTINGS.items():
                cur.execute(
                    "INSERT OR IGNORE INTO court_case_config (key, value, description) VALUES (?, ?, ?)",
                    (key, val, desc),
                )

            # Seed initial rules if empty
            cur.execute("SELECT COUNT(*) AS count FROM court_case_rules")
            if cur.fetchone()["count"] == 0:
                for f_name, pat, repl, prio, is_reg, desc in DEFAULT_RULES:
                    cur.execute(
                        """
                        INSERT INTO court_case_rules 
                        (field_name, pattern, replacement, priority, is_regex, description)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (f_name, pat, repl, prio, is_reg, desc),
                    )
            conn.commit()

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT value FROM court_case_config WHERE key = ?", (key,))
            row = cur.fetchone()
            if row:
                return row["value"]
            return default

    def set_setting(self, key: str, value: str, description: str | None = None) -> None:
        with self._get_connection() as conn:
            cur = conn.cursor()
            if description is not None:
                cur.execute(
                    """
                    INSERT INTO court_case_config (key, value, description)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, description = excluded.description
                    """,
                    (key, value, description),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO court_case_config (key, value)
                    VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, value),
                )
            conn.commit()

    def list_settings(self) -> dict[str, str]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT key, value FROM court_case_config")
            return {row["key"]: row["value"] for row in cur.fetchall()}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_court_case_config.py -v`  
Expected: PASS

---

### Task 2: Implement Rules CRUD, Short-Name Resolution & Title Templating

**Files:**
- Modify: `src/bharat_courts/districtcourts/config_db.py`
- Test: `tests/test_court_case_config.py`

- [ ] **Step 1: Write failing tests for rules CRUD, fallback short names, and title templating**

Append to `tests/test_court_case_config.py`:
```python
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
    assert (
        custom_title
        == "MM-Bvi (Maharashtra - Mumbai CMM Courts - Borivali, MM Court) - CC/456/2024 - State vs John Doe"
    )

    # Missing tokens do not crash
    missing_tpl = "{court_complex} | {non_existent_token} | {parties}"
    safe_title = temp_db.format_title(case_data, template=missing_tpl)
    assert safe_title == "MM-Bvi |  | State vs John Doe"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_court_case_config.py -v`  
Expected: FAIL with `AttributeError: 'CourtCaseConfigDB' object has no attribute 'get_rules'`

- [ ] **Step 3: Implement rules CRUD, resolution, and title formatting in `CourtCaseConfigDB`**

Update `src/bharat_courts/districtcourts/config_db.py`:
```python
def get_rules(self, field_name: str | None = None) -> list[FieldRule]:
    with self._get_connection() as conn:
        cur = conn.cursor()
        if field_name:
            cur.execute(
                """
                SELECT id, field_name, pattern, replacement, priority, is_regex, description
                FROM court_case_rules
                WHERE field_name = ?
                ORDER BY priority ASC, id ASC
                """,
                (field_name,),
            )
        else:
            cur.execute(
                """
                SELECT id, field_name, pattern, replacement, priority, is_regex, description
                FROM court_case_rules
                ORDER BY field_name ASC, priority ASC, id ASC
                """
            )
        return [
            FieldRule(
                id=row["id"],
                field_name=row["field_name"],
                pattern=row["pattern"],
                replacement=row["replacement"],
                priority=row["priority"],
                is_regex=bool(row["is_regex"]),
                description=row["description"] or "",
            )
            for row in cur.fetchall()
        ]


def add_rule(
    self,
    field_name: str,
    pattern: str,
    replacement: str,
    priority: int = 100,
    is_regex: bool = True,
    description: str = "",
) -> int:
    with self._get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO court_case_rules 
            (field_name, pattern, replacement, priority, is_regex, description)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (field_name, pattern, replacement, priority, 1 if is_regex else 0, description),
        )
        conn.commit()
        return cur.lastrowid


def update_rule(
    self,
    rule_id: int,
    field_name: str,
    pattern: str,
    replacement: str,
    priority: int = 100,
    is_regex: bool = True,
    description: str = "",
) -> None:
    with self._get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE court_case_rules
            SET field_name = ?, pattern = ?, replacement = ?, priority = ?, is_regex = ?, description = ?
            WHERE id = ?
            """,
            (
                field_name,
                pattern,
                replacement,
                priority,
                1 if is_regex else 0,
                description,
                rule_id,
            ),
        )
        conn.commit()


def delete_rule(self, rule_id: int) -> None:
    with self._get_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM court_case_rules WHERE id = ?", (rule_id,))
        conn.commit()


def resolve_short_name(self, field_name: str, original_value: str | None) -> str:
    """Resolve short name using rules. If none match, returns original_value."""
    if not original_value:
        return ""

    rules = self.get_rules(field_name)
    for r in rules:
        if r.is_regex:
            try:
                compiled = re.compile(r.pattern, re.IGNORECASE)
                if compiled.search(original_value):
                    return compiled.sub(r.replacement, original_value).strip()
            except re.error:
                continue
        else:
            if r.pattern.lower() in original_value.lower():
                return r.replacement.strip()

    return original_value


def format_title(self, case_dict: dict[str, Any], template: str | None = None) -> str:
    """Format title using template and case data with short names and raw values."""
    tpl = (
        template
        or self.get_setting("title_template")
        or "{court_complex} | {case_number} | {case_stage} | {parties}"
    )

    # Build token dictionary
    context: dict[str, str] = {}
    for k, v in case_dict.items():
        context[k] = str(v) if v is not None else ""
        context[f"{k}_orig"] = str(v) if v is not None else ""

    # Resolve short names for supported fields
    for field in ("court_complex", "case_number", "case_stage", "court_number_and_judge"):
        orig_val = case_dict.get(field, "")
        context[field] = self.resolve_short_name(field, orig_val)

    class SafeDict(dict):
        def __missing__(self, key: str) -> str:
            return ""

    formatter = string.Formatter()
    return formatter.vformat(tpl, (), SafeDict(context)).strip()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_court_case_config.py -v`  
Expected: PASS

---

### Task 3: Dynamic Column Provisioning & Multi-field Sync in `PersonalListsClient`

**Files:**
- Modify: `src/bharat_courts/integrations/ms_lists.py`
- Test: `tests/test_ms_lists.py`

- [ ] **Step 1: Write failing tests for `ensure_columns()` and expanded upsert**

Add to `tests/test_ms_lists.py`:
```python
import pytest
from unittest.mock import AsyncMock, patch
from bharat_courts.integrations.ms_lists import PersonalListsClient


@pytest.mark.asyncio
async def test_ensure_columns_creates_missing_fields():
    client = PersonalListsClient(
        "https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e_f5b969a95d74bb55"
    )

    # Mock resolve_fields returning only Title and CNR
    client.resolve_fields = AsyncMock(return_value={"title": "Title", "cnr no": "CNR_x0020_No"})
    client.add_field = AsyncMock(return_value={"InternalName": "NewField"})

    fields_to_ensure = [
        {"name": "Case Stage", "type": 2},
        {"name": "Next Hearing Date", "type": 4},
        {"name": "CNR No", "type": 2},  # Already present
    ]

    created = await client.ensure_columns(fields_to_ensure)
    assert "Case Stage" in created
    assert "Next Hearing Date" in created
    assert "CNR No" not in created
    assert client.add_field.call_count == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_ms_lists.py::test_ensure_columns_creates_missing_fields -v`  
Expected: FAIL with `AttributeError: 'PersonalListsClient' object has no attribute 'ensure_columns'`

- [ ] **Step 3: Implement `add_field()`, `ensure_columns()`, and expanded `upsert_hearing()`**

In `src/bharat_courts/integrations/ms_lists.py`:
1. Add `add_field(title: str, field_type_kind: int = 2)` method:
```python
    async def add_field(self, title: str, field_type_kind: int = 2) -> dict[str, Any]:
        """Create a new column in the Microsoft List via SharePoint REST API."""
        payload: dict[str, Any] = {
            "Title": title,
            "FieldTypeKind": field_type_kind,
            "Required": False,
            "EnforceUniqueValues": False,
            "StaticName": title.replace(" ", "_x0020_"),
        }
        if field_type_kind == 4:  # DateTime
            payload["DisplayFormat"] = 0  # DateOnly

        resp, text = await self._send_request(
            "POST",
            f"{self.api_list}/Fields",
            headers=self._get_headers(),
            data=payload,
        )
        if resp.status not in (200, 201):
            raise RuntimeError(f"Failed to create field '{title}' (HTTP {resp.status}): {text}")
        
        # Invalidate field cache so next resolve_fields() fetches the new columns
        self._field_map = {}
        return json.loads(text)
```
2. Add `ensure_columns(fields: list[dict[str, Any]] | None = None) -> list[str]`:
```python
    async def ensure_columns(self, fields: list[dict[str, Any]] | None = None) -> list[str]:
        """Ensure all required columns exist in the list. Returns names of created fields."""
        target_fields = fields or [
            {"name": "State", "type": 2},
            {"name": "District", "type": 2},
            {"name": "Court Complex", "type": 2},
            {"name": "Establishment", "type": 2},
            {"name": "CNR Number", "type": 2},
            {"name": "Case Number", "type": 2},
            {"name": "Parties", "type": 2},
            {"name": "Case Stage", "type": 2},
            {"name": "Case Type", "type": 2},
            {"name": "Court Number and Judge", "type": 2},
            {"name": "Registration Number", "type": 2},
            {"name": "Next Hearing Date", "type": 4},
        ]
        
        current_map = await self.resolve_fields()
        created = []
        for f in target_fields:
            name = f["name"]
            f_type = f.get("type", 2)
            # Check if name is already recognized
            if lookup_field(current_map, [name, name.lower()], "") == "":
                try:
                    await self.add_field(name, field_type_kind=f_type)
                    created.append(name)
                    logger.info("Successfully created missing column '%s' in Microsoft List", name)
                except Exception as ex:
                    logger.warning("Could not auto-create column '%s': %s", name, ex)
        
        if created:
            await self.resolve_fields()
        return created
```
3. Update `upsert_hearing()` to accept all optional case metadata (`title`, `case_stage`, `case_type`, `court_number_and_judge`, `registration_number`, `state`, `district`, `establishment`):
```python
async def upsert_hearing(
    self,
    cnr: str,
    case_no: str,
    parties: str,
    next_hearing_date: date | datetime | str | None,
    court_name: str,
    title: str | None = None,
    case_stage: str | None = None,
    case_type: str | None = None,
    court_number_and_judge: str | None = None,
    registration_number: str | None = None,
    state: str | None = None,
    district: str | None = None,
    establishment: str | None = None,
) -> str:
    field_map = await self.resolve_fields()

    # Map fields
    k_title = lookup_field(field_map, ["title"], "Title")
    k_parties = lookup_field(field_map, ["parties", "party"], "Title")
    k_hearing = lookup_field(
        field_map,
        ["next hearing", "next hearing date", "next_hearing", "hearing"],
        "Next_x0020_Hearing",
    )
    k_case_no = lookup_field(
        field_map, ["case no", "case number", "case_no", "caseno"], "Case_x0020_No"
    )
    k_cnr = lookup_field(
        field_map, ["cnr no", "cnr number", "cnr_no", "cnrno", "cnr"], "CNR_x0020_No"
    )
    k_court = lookup_field(field_map, ["court complex", "court", "court name", "complex"], "Court")
    k_stage = lookup_field(field_map, ["case stage", "stage"], "Case_x0020_Stage")
    k_type = lookup_field(field_map, ["case type", "type"], "Case_x0020_Type")
    k_judge = lookup_field(
        field_map, ["court number and judge", "judge"], "Court_x0020_Number_x0020_and_x0020_Judge"
    )
    k_reg = lookup_field(field_map, ["registration number", "reg no"], "Registration_x0020_Number")
    k_state = lookup_field(field_map, ["state"], "State")
    k_dist = lookup_field(field_map, ["district"], "District")
    k_est = lookup_field(field_map, ["establishment"], "Establishment")

    payload: dict[str, Any] = {
        k_case_no: case_no,
        k_cnr: cnr,
        k_court: court_name,
    }
    # If title is supplied, write it to the primary Title column; otherwise write parties
    payload[k_title] = title if title else parties
    if k_parties != k_title:
        payload[k_parties] = parties

    if next_hearing_date:
        if isinstance(next_hearing_date, (datetime, date)):
            payload[k_hearing] = next_hearing_date.strftime("%Y-%m-%d")
        else:
            s = str(next_hearing_date).strip()
            payload[k_hearing] = s[:10] if len(s) >= 10 and s[4] == "-" else s

    for val, key in [
        (case_stage, k_stage),
        (case_type, k_type),
        (court_number_and_judge, k_judge),
        (registration_number, k_reg),
        (state, k_state),
        (district, k_dist),
        (establishment, k_est),
    ]:
        if val and key in field_map.values():
            payload[key] = val

    existing = await self.find_item_by_cnr(cnr)
    if existing:
        item_id = existing.get("Id") or existing.get("ID")
        changed = False
        for k, v in payload.items():
            existing_val = existing.get(k)
            if k == k_hearing and existing_val and v:
                if str(existing_val)[:10] != str(v)[:10]:
                    changed = True
            elif existing_val != v:
                changed = True

        if changed:
            await self.update_item(item_id, payload)
            return "updated"
        return "unchanged"
    else:
        await self.add_item(payload)
        return "created"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_ms_lists.py -v`  
Expected: PASS

---

### Task 4: Integrate `CourtCaseConfigDB` into `examples/DistrictSearch.py`

**Files:**
- Modify: `examples/DistrictSearch.py`
- Test: `tests/test_district_search_resolver.py`

- [ ] **Step 1: Write failing tests for config-driven CSV export and title formatting in DistrictSearch**

Append to `tests/test_district_search_resolver.py`:
```python
from bharat_courts.districtcourts.config_db import CourtCaseConfigDB


def test_save_cases_to_csv_with_title_and_short_names(tmp_path):
    from examples.DistrictSearch import save_cases_to_csv, CSV_FIELDNAMES

    assert "title" in CSV_FIELDNAMES
    assert "court_complex_orig" in CSV_FIELDNAMES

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

    import csv

    with open(csv_file, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))
    assert len(reader) == 1
    assert reader[0]["title"] == "MM-Bvi | CC/101 | Hearing | A vs B"
    assert reader[0]["court_complex"] == "MM-Bvi"
    assert reader[0]["court_complex_orig"] == "Maharashtra - Mumbai CMM Courts - Borivali, MM Court"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_district_search_resolver.py::test_save_cases_to_csv_with_title_and_short_names -v`  
Expected: FAIL with `AssertionError: assert 'title' in ['state', ...]`

- [ ] **Step 3: Update `examples/DistrictSearch.py`**

In `examples/DistrictSearch.py`:
1. Import `CourtCaseConfigDB`.
2. Update `CSV_FIELDNAMES`:
```python
CSV_FIELDNAMES = [
    "title",
    "state",
    "district",
    "court_complex",
    "court_complex_orig",
    "establishment",
    "cnr_number",
    "case_number",
    "case_number_orig",
    "parties",
    "case_stage",
    "case_stage_orig",
    "case_type",
    "court_number_and_judge",
    "court_number_and_judge_orig",
    "registration_number",
    "next_hearing_date",
]
```
3. Update `scan_resolved_courts()`:
   - Accept `config_db: CourtCaseConfigDB`.
   - Resolve short names for `court_complex`, `case_number`, `case_stage`, `court_number_and_judge`.
   - Compute `title = config_db.format_title(case_dict)`.
   - Populate `found_cases` with both short and original fields.
   - Only execute `save_cases_to_csv()` if `config_db.get_setting("enable_csv_export", "false").lower() in ("1", "true", "yes")`.
   - If `lists_client` is active and `config_db.get_setting("ms_lists_auto_create_columns", "true").lower() in ("1", "true", "yes")`, call `await lists_client.ensure_columns()`.
   - Call `lists_client.upsert_hearing` with all metadata and templated `title`.
4. In `main()`:
   - Instantiate `config_db = CourtCaseConfigDB()`.
   - Read `ms_lists_url` from config if not provided in env/default.
   - Pass `config_db` to `scan_resolved_courts()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_district_search_resolver.py -v`  
Expected: PASS

---

### Task 5: Build Cross-Platform Tkinter Desktop UI (`examples/CourtCaseConfigApp.py`)

**Files:**
- Create: `examples/CourtCaseConfigApp.py`
- Test: `tests/test_court_case_config_app.py`

- [ ] **Step 1: Write headless unit test for `CourtCaseConfigApp` model and controllers**

Create `tests/test_court_case_config_app.py`:
```python
import pytest
from pathlib import Path
from bharat_courts.districtcourts.config_db import CourtCaseConfigDB
from examples.CourtCaseConfigApp import CourtCaseConfigApp


def test_app_model_logic_without_gui(tmp_path: Path):
    db_path = tmp_path / "test_gui_config.db"
    db = CourtCaseConfigDB(db_path=db_path)

    # Test setting save and rule evaluation logic utilized by app
    db.set_setting("enable_csv_export", "true")
    assert db.get_setting("enable_csv_export") == "true"

    test_val = "1-PRINCIPAL SENIOR CIVIL JUDGE"
    res = db.resolve_short_name("court_number_and_judge", test_val)
    assert res == "1-Sr Civil Judge"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_court_case_config_app.py -v`  
Expected: FAIL with `ModuleNotFoundError: No module named 'examples.CourtCaseConfigApp'`

- [ ] **Step 3: Implement `examples/CourtCaseConfigApp.py` using `tkinter` and `ttk`**

Create `examples/CourtCaseConfigApp.py`:
```python
"""Cross-platform Tkinter desktop application to manage court case rules and settings."""

from __future__ import annotations

import sys
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from bharat_courts.districtcourts.config_db import CourtCaseConfigDB, FieldRule

FIELDS = [
    ("court_complex", "Court Complex"),
    ("case_number", "Case Number"),
    ("case_stage", "Case Stage"),
    ("court_number_and_judge", "Court Number & Judge"),
]


class RuleDialog(tk.Toplevel):
    """Modal dialog to add or edit a rule."""

    def __init__(self, parent, rule: FieldRule | None = None, field_name: str = "court_complex"):
        super().__init__(parent)
        self.title("Edit Rule" if rule else "Add Rule")
        self.geometry("450x300")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.rule = rule
        self.result: dict[str, Any] | None = None
        self.field_name = rule.field_name if rule else field_name

        frame = ttk.Frame(self, padding="15")
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Pattern:").grid(row=0, column=0, sticky="w", pady=4)
        self.pattern_var = tk.StringVar(value=rule.pattern if rule else "")
        ttk.Entry(frame, textvariable=self.pattern_var, width=35).grid(row=0, column=1, pady=4)

        ttk.Label(frame, text="Replacement:").grid(row=1, column=0, sticky="w", pady=4)
        self.repl_var = tk.StringVar(value=rule.replacement if rule else "")
        ttk.Entry(frame, textvariable=self.repl_var, width=35).grid(row=1, column=1, pady=4)

        ttk.Label(frame, text="Priority:").grid(row=2, column=0, sticky="w", pady=4)
        self.prio_var = tk.IntVar(value=rule.priority if rule else 100)
        ttk.Spinbox(frame, from_=1, to=1000, textvariable=self.prio_var, width=10).grid(
            row=2, column=1, sticky="w", pady=4
        )

        self.is_regex_var = tk.BooleanVar(value=rule.is_regex if rule else True)
        ttk.Checkbutton(frame, text="Is Regular Expression", variable=self.is_regex_var).grid(
            row=3, column=1, sticky="w", pady=4
        )

        ttk.Label(frame, text="Description:").grid(row=4, column=0, sticky="w", pady=4)
        self.desc_var = tk.StringVar(value=rule.description if rule else "")
        ttk.Entry(frame, textvariable=self.desc_var, width=35).grid(row=4, column=1, pady=4)

        btn_box = ttk.Frame(frame)
        btn_box.grid(row=5, column=0, columnspan=2, pady=15)
        ttk.Button(btn_box, text="Save", command=self._on_save).pack(side="left", padx=5)
        ttk.Button(btn_box, text="Cancel", command=self.destroy).pack(side="left", padx=5)

    def _on_save(self):
        pat = self.pattern_var.get().strip()
        repl = self.repl_var.get().strip()
        if not pat:
            messagebox.showerror("Validation Error", "Pattern cannot be empty.", parent=self)
            return

        self.result = {
            "field_name": self.field_name,
            "pattern": pat,
            "replacement": repl,
            "priority": self.prio_var.get(),
            "is_regex": self.is_regex_var.get(),
            "description": self.desc_var.get().strip(),
        }
        self.destroy()


class CourtCaseConfigApp:
    """Tkinter Desktop UI for managing court case rules & settings."""

    def __init__(self, root: tk.Tk, db: CourtCaseConfigDB | None = None):
        self.root = root
        self.root.title("Court Case Configuration & Rules Manager")
        self.root.geometry("820x620")
        self.db = db or CourtCaseConfigDB()

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)

        # Settings Tab
        self._build_settings_tab()

        # Rules Tabs for each field
        self.rule_trees: dict[str, ttk.Treeview] = {}
        for field_key, field_label in FIELDS:
            self._build_field_rules_tab(field_key, field_label)

    def _build_settings_tab(self):
        tab = ttk.Frame(self.notebook, padding="15")
        self.notebook.add(tab, text="General Settings")

        # CSV Export
        ttk.Label(tab, text="CSV Export Settings", font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", pady=(0, 5)
        )
        self.csv_enabled_var = tk.BooleanVar(
            value=self.db.get_setting("enable_csv_export", "false").lower() in ("1", "true", "yes")
        )
        ttk.Checkbutton(tab, text="Enable CSV Export", variable=self.csv_enabled_var).pack(
            anchor="w", pady=2
        )

        p_frame = ttk.Frame(tab)
        p_frame.pack(fill="x", pady=2)
        ttk.Label(p_frame, text="CSV Output Path:").pack(side="left")
        self.csv_path_var = tk.StringVar(
            value=self.db.get_setting("csv_output_path", "found_cases.csv")
        )
        ttk.Entry(p_frame, textvariable=self.csv_path_var, width=40).pack(side="left", padx=10)

        ttk.Separator(tab, orient="horizontal").pack(fill="x", pady=15)

        # Microsoft Lists
        ttk.Label(tab, text="Microsoft Lists Settings", font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", pady=(0, 5)
        )
        l_frame = ttk.Frame(tab)
        l_frame.pack(fill="x", pady=2)
        ttk.Label(l_frame, text="Lists URL:").pack(side="left")
        self.ms_url_var = tk.StringVar(value=self.db.get_setting("ms_lists_url", ""))
        ttk.Entry(l_frame, textvariable=self.ms_url_var, width=55).pack(side="left", padx=10)

        self.auto_col_var = tk.BooleanVar(
            value=self.db.get_setting("ms_lists_auto_create_columns", "true").lower()
            in ("1", "true", "yes")
        )
        ttk.Checkbutton(
            tab, text="Auto-create missing columns in Microsoft List", variable=self.auto_col_var
        ).pack(anchor="w", pady=4)

        ttk.Separator(tab, orient="horizontal").pack(fill="x", pady=15)

        # Title Template
        ttk.Label(tab, text="Title Template Settings", font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", pady=(0, 5)
        )
        t_frame = ttk.Frame(tab)
        t_frame.pack(fill="x", pady=2)
        self.title_tpl_var = tk.StringVar(
            value=self.db.get_setting(
                "title_template", "{court_complex} | {case_number} | {case_stage} | {parties}"
            )
        )
        self.title_tpl_var.trace_add("write", lambda *args: self._update_title_preview())
        ttk.Entry(t_frame, textvariable=self.title_tpl_var, width=65).pack(side="left")

        # Live Preview Panel
        prev_box = ttk.LabelFrame(tab, text="Live Title Preview", padding="10")
        prev_box.pack(fill="x", pady=10)
        self.preview_lbl = ttk.Label(prev_box, text="", font=("TkDefaultFont", 10, "italic"))
        self.preview_lbl.pack(anchor="w")
        self._update_title_preview()

        # Save Button
        ttk.Button(tab, text="Save Settings", command=self._save_settings).pack(pady=15)

    def _update_title_preview(self):
        sample = {
            "court_complex": "Maharashtra - Mumbai CMM Courts - Borivali, MM Court",
            "case_number": "CC/1234/2024",
            "case_stage": "APPEARANCE (HEARING)",
            "court_number_and_judge": "1-PRINCIPAL SENIOR CIVIL JUDGE",
            "parties": "Kaushik vs State of Maharashtra",
            "cnr_number": "MHMM010012342024",
        }
        res = self.db.format_title(sample, template=self.title_tpl_var.get())
        if hasattr(self, "preview_lbl"):
            self.preview_lbl.config(text=res)

    def _save_settings(self):
        self.db.set_setting("enable_csv_export", "true" if self.csv_enabled_var.get() else "false")
        self.db.set_setting("csv_output_path", self.csv_path_var.get().strip())
        self.db.set_setting("ms_lists_url", self.ms_url_var.get().strip())
        self.db.set_setting(
            "ms_lists_auto_create_columns", "true" if self.auto_col_var.get() else "false"
        )
        self.db.set_setting("title_template", self.title_tpl_var.get().strip())
        messagebox.showinfo("Saved", "Settings successfully saved to database!", parent=self.root)

    def _build_field_rules_tab(self, field_key: str, field_label: str):
        tab = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(tab, text=field_label)

        # Action Buttons
        btn_bar = ttk.Frame(tab)
        btn_bar.pack(fill="x", pady=(0, 5))
        ttk.Button(btn_bar, text="Add Rule", command=lambda: self._add_rule(field_key)).pack(
            side="left", padx=2
        )
        ttk.Button(btn_bar, text="Edit Rule", command=lambda: self._edit_rule(field_key)).pack(
            side="left", padx=2
        )
        ttk.Button(btn_bar, text="Delete Rule", command=lambda: self._delete_rule(field_key)).pack(
            side="left", padx=2
        )

        # Treeview Table
        cols = ("id", "priority", "pattern", "replacement", "is_regex", "description")
        tree = ttk.Treeview(tab, columns=cols, show="headings", height=12)
        tree.heading("id", text="ID")
        tree.heading("priority", text="Priority")
        tree.heading("pattern", text="Pattern")
        tree.heading("replacement", text="Replacement (Short)")
        tree.heading("is_regex", text="Regex?")
        tree.heading("description", text="Description")

        tree.column("id", width=40, anchor="center")
        tree.column("priority", width=60, anchor="center")
        tree.column("pattern", width=180)
        tree.column("replacement", width=140)
        tree.column("is_regex", width=60, anchor="center")
        tree.column("description", width=180)

        tree.pack(fill="both", expand=True)
        self.rule_trees[field_key] = tree
        self._load_rules_for_field(field_key)

        # Live Tester
        test_frame = ttk.LabelFrame(tab, text="Live Rule Tester", padding="8")
        test_frame.pack(fill="x", pady=10)

        ttk.Label(test_frame, text="Sample Input:").pack(side="left")
        test_in = ttk.Entry(test_frame, width=35)
        test_in.pack(side="left", padx=5)

        res_lbl = ttk.Label(test_frame, text="Result: ", font=("TkDefaultFont", 10, "bold"))
        res_lbl.pack(side="left", padx=10)

        def _on_test_change(*args):
            val = test_in.get()
            out = self.db.resolve_short_name(field_key, val)
            res_lbl.config(text=f"Result: {out}")

        test_in.bind("<KeyRelease>", _on_test_change)

    def _load_rules_for_field(self, field_key: str):
        tree = self.rule_trees[field_key]
        for row in tree.get_children():
            tree.delete(row)

        for r in self.db.get_rules(field_key):
            tree.insert(
                "",
                "end",
                iid=str(r.id),
                values=(
                    r.id,
                    r.priority,
                    r.pattern,
                    r.replacement,
                    "Yes" if r.is_regex else "No",
                    r.description,
                ),
            )

    def _add_rule(self, field_key: str):
        dialog = RuleDialog(self.root, field_name=field_key)
        self.root.wait_window(dialog)
        if dialog.result:
            self.db.add_rule(**dialog.result)
            self._load_rules_for_field(field_key)

    def _edit_rule(self, field_key: str):
        tree = self.rule_trees[field_key]
        sel = tree.selection()
        if not sel:
            messagebox.showwarning("Selection", "Please select a rule to edit.", parent=self.root)
            return
        rule_id = int(sel[0])
        rule = [r for r in self.db.get_rules(field_key) if r.id == rule_id][0]
        dialog = RuleDialog(self.root, rule=rule, field_name=field_key)
        self.root.wait_window(dialog)
        if dialog.result:
            self.db.update_rule(rule_id=rule_id, **dialog.result)
            self._load_rules_for_field(field_key)

    def _delete_rule(self, field_key: str):
        tree = self.rule_trees[field_key]
        sel = tree.selection()
        if not sel:
            messagebox.showwarning("Selection", "Please select a rule to delete.", parent=self.root)
            return
        rule_id = int(sel[0])
        if messagebox.askyesno(
            "Confirm", "Are you sure you want to delete this rule?", parent=self.root
        ):
            self.db.delete_rule(rule_id)
            self._load_rules_for_field(field_key)


def main():
    root = tk.Tk()
    app = CourtCaseConfigApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_court_case_config_app.py -v`  
Expected: PASS

---

### Task 6: Run Full Regression Test Suite & Linters

**Files:**
- Run pytest across all unit tests
- Run ruff check and ruff format

- [ ] **Step 1: Run complete pytest suite**

Run: `pytest -v`  
Expected: All 250+ unit tests pass.

- [ ] **Step 2: Run ruff check and format**

Run: `ruff check .` and `ruff format --check .`  
Expected: Clean lint and formatting output.
