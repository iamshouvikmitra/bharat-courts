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
    "enable_manual_captcha_fallback": (
        "true",
        "Prompt user for manual CAPTCHA after 5 failed OCR attempts",
    ),
}

DEFAULT_TARGET_COURTS = [
    # (state_name, state_code, dist_name, dist_code, complex_name,
    #  complex_code, short_name, est_codes, needs_est, is_active)
    (
        "Uttar Pradesh",
        "13",
        "Gorakhpur",
        "1",
        "Gorakhpur District Court Complex",
        "1",
        "DC-Gkp",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Thane",
        "1",
        "Thane, District and Sessions Court",
        "1",
        "Thane-DC",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Thane",
        "1",
        "Mira Bhayandar, Civil and Criminal Court",
        "2",
        "Thane-MB",
        "",
        0,
        1,
    ),
    ("Maharashtra", "1", "Thane", "1", "Vasai, District and Addl Sessions", "3", "Vasai", "", 0, 1),
    (
        "Maharashtra",
        "1",
        "Maharashtra Family Courts",
        "1",
        "Bandra, Family Court",
        "1",
        "FC-Bandra",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Mumbai Small Causes Court",
        "1",
        "Mumbai, Small Causes Court",
        "1",
        "SCC-Mum",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Mumbai Small Causes Court",
        "1",
        "Bandra, Small Causes Court",
        "2",
        "SCC-BB",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Mumbai City Civil Court",
        "1",
        "Sewree, City Civil Court",
        "1",
        "CCC-Sewree",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Mumbai City Civil Court",
        "1",
        "Mumbai City Sessions Court",
        "2",
        "CSC-Mum",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Mumbai City Civil Court",
        "1",
        "Dindoshi, City Civil Court",
        "3",
        "CCC-Din",
        "",
        0,
        1,
    ),
    (
        "Maharashtra",
        "1",
        "Mumbai City Civil Court",
        "1",
        "Mumbai, City Civil Court",
        "4",
        "CCC-Mum",
        "",
        0,
        1,
    ),
    ("Maharashtra", "1", "Mumbai CMM Courts", "1", "Borivali, MM Court", "1", "MM-Bvi", "", 0, 1),
    (
        "Maharashtra",
        "1",
        "Mumbai CMM Courts",
        "1",
        "Andheri, MM Court",
        "2",
        "MM-Andheri",
        "",
        0,
        1,
    ),
]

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
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS court_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    state_name TEXT NOT NULL,
                    state_code TEXT NOT NULL,
                    dist_name TEXT NOT NULL,
                    dist_code TEXT NOT NULL,
                    complex_name TEXT NOT NULL,
                    complex_code TEXT NOT NULL,
                    short_name TEXT NOT NULL,
                    est_codes TEXT DEFAULT '',
                    needs_est INTEGER DEFAULT 0,
                    is_active INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

            # Seed default settings
            for key, (val, desc) in DEFAULT_SETTINGS.items():
                cur.execute(
                    """
                    INSERT OR IGNORE INTO court_case_config (key, value, description)
                    VALUES (?, ?, ?)
                    """,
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

            # Seed initial court targets if empty
            cur.execute("SELECT COUNT(*) AS count FROM court_targets")
            if cur.fetchone()["count"] == 0:
                for row in DEFAULT_TARGET_COURTS:
                    cur.execute(
                        """
                        INSERT INTO court_targets
                        (state_name, state_code, dist_name, dist_code, complex_name,
                         complex_code, short_name, est_codes, needs_est, is_active)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        row,
                    )
            conn.commit()

    def get_targets(self, active_only: bool = False) -> list[CourtTarget]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            query = """
                SELECT id, state_name, state_code, dist_name, dist_code,
                       complex_name, complex_code, short_name, est_codes,
                       needs_est, is_active
                FROM court_targets
            """
            if active_only:
                query += " WHERE is_active = 1"
            query += " ORDER BY id ASC"
            cur.execute(query)
            return [
                CourtTarget(
                    id=row["id"],
                    state_name=row["state_name"],
                    state_code=row["state_code"],
                    dist_name=row["dist_name"],
                    dist_code=row["dist_code"],
                    complex_name=row["complex_name"],
                    complex_code=row["complex_code"],
                    short_name=row["short_name"],
                    est_codes=row["est_codes"] or "",
                    needs_est=bool(row["needs_est"]),
                    is_active=bool(row["is_active"]),
                )
                for row in cur.fetchall()
            ]

    def add_target(
        self,
        state_name: str,
        state_code: str,
        dist_name: str,
        dist_code: str,
        complex_name: str,
        complex_code: str,
        short_name: str,
        est_codes: str = "",
        needs_est: bool = False,
        is_active: bool = True,
    ) -> int:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO court_targets
                (state_name, state_code, dist_name, dist_code, complex_name,
                 complex_code, short_name, est_codes, needs_est, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    state_name,
                    state_code,
                    dist_name,
                    dist_code,
                    complex_name,
                    complex_code,
                    short_name,
                    est_codes,
                    1 if needs_est else 0,
                    1 if is_active else 0,
                ),
            )
            conn.commit()
            return cur.lastrowid  # type: ignore[return-value]

    def update_target(self, target_id: int, **kwargs: Any) -> None:
        if not kwargs:
            return
        fields = []
        vals = []
        for k, v in kwargs.items():
            fields.append(f"{k} = ?")
            if isinstance(v, bool):
                vals.append(1 if v else 0)
            else:
                vals.append(v)
        vals.append(target_id)
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE court_targets SET {', '.join(fields)} WHERE id = ?",
                tuple(vals),
            )
            conn.commit()

    def delete_target(self, target_id: int) -> None:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM court_targets WHERE id = ?", (target_id,))
            conn.commit()

    def toggle_target_active(self, target_id: int) -> bool:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE court_targets
                SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END
                WHERE id = ?
                """,
                (target_id,),
            )
            cur.execute("SELECT is_active FROM court_targets WHERE id = ?", (target_id,))
            row = cur.fetchone()
            conn.commit()
            return bool(row["is_active"]) if row else False

    def reset_targets_to_defaults(self) -> None:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM court_targets")
            for row in DEFAULT_TARGET_COURTS:
                cur.execute(
                    """
                    INSERT INTO court_targets
                    (state_name, state_code, dist_name, dist_code, complex_name,
                     complex_code, short_name, est_codes, needs_est, is_active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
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
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        description = excluded.description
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
                SET field_name = ?, pattern = ?, replacement = ?, priority = ?,
                    is_regex = ?, description = ?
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
