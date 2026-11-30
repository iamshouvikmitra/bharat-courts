"""Personal Microsoft Lists client using Playwright persistent browser context."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

logger = logging.getLogger(__name__)


def parse_lists_url(url: str) -> tuple[str, str]:
    """Extract (list_guid, user_id) from personal lists.live.com URL.

    Example URL:
    https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e%5Ff5b969a95d74bb55
    """
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    raw_list_id = qs.get("listId", [""])[0]
    raw_list_id = unquote(raw_list_id)

    parts = raw_list_id.split("_")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError(
            f"Invalid listId format '{raw_list_id}'. Expected '{{list_guid}}_{{user_id}}'"
        )

    list_hex, user_id = parts[0], parts[1]
    if len(list_hex) == 32 and "-" not in list_hex:
        list_guid = (
            f"{list_hex[:8]}-{list_hex[8:12]}-{list_hex[12:16]}-{list_hex[16:20]}-{list_hex[20:]}"
        )
    else:
        list_guid = list_hex

    return list_guid, user_id


def normalize_field_map(fields: list[dict[str, Any]]) -> dict[str, str]:
    """Map display names (lowercase) to SharePoint EntityPropertyName or InternalName."""
    mapping: dict[str, str] = {}
    for f in fields:
        title = f.get("Title", "").strip().lower()
        internal = f.get("EntityPropertyName") or f.get("InternalName", "")
        field_type = f.get("TypeAsString", "")

        # In SharePoint, LinkTitle and LinkTitleNoMenu are computed fields that display Title.
        # When a user renames the Title column (e.g. to "Parties"), LinkTitle inherits that
        # display name, but the underlying writable text column remains 'Title'.
        if internal in ("LinkTitle", "LinkTitleNoMenu"):
            if title:
                mapping[title] = "Title"
            continue

        # Skip other computed / read-only fields as they cannot be written to
        if field_type == "Computed":
            continue

        if title and internal:
            mapping[title] = internal

    # Fallbacks for standard columns
    if "parties" not in mapping and "title" in mapping:
        mapping["parties"] = mapping["title"]
    elif "parties" not in mapping:
        mapping["parties"] = "Title"

    return mapping


def lookup_field(field_map: dict[str, str], candidates: list[str], fallback: str) -> str:
    """Find property name by trying candidate display names, substring match, then fallback."""
    # 1. Exact match on normalized candidate
    for c in candidates:
        if c.lower() in field_map:
            return field_map[c.lower()]

    # 2. Substring match
    for c in candidates:
        c_low = c.lower()
        for k, v in field_map.items():
            if c_low in k or k in c_low:
                return v

    return fallback


class PersonalListsClient:
    """Async client for personal Microsoft Lists (lists.live.com)."""

    def __init__(
        self,
        list_url: str,
        session_dir: str | Path = ".ms_lists_session",
        force_login: bool = False,
    ):
        self.list_url = list_url
        self.session_dir = Path(session_dir)
        self.force_login = force_login
        self.state_file = self.session_dir / "storage_state.json"
        self.list_guid, self.user_id = parse_lists_url(list_url)
        self.base_site = f"https://lists.live.com/personal/{self.user_id}"
        self.api_list = f"{self.base_site}/_api/Web/Lists(guid'{self.list_guid}')"

        self._playwright = None
        self._context = None
        self._page = None
        self._request_digest: str | None = None
        self._field_map: dict[str, str] = {}

    async def _restore_storage_state(self):
        """Restore saved cookies into the current context."""
        if self.force_login or not self.state_file.exists():
            return
        try:
            state = json.loads(self.state_file.read_text())
            cookies = state.get("cookies", [])
            if cookies and self._context:
                await self._context.add_cookies(cookies)
        except Exception as e:
            logger.warning("Could not restore storage state: %s", e)

    async def _save_storage_state(self):
        """Export all session and persistent cookies to storage_state.json."""
        if not self._context:
            return
        try:
            await self._context.storage_state(path=str(self.state_file))
        except Exception as e:
            logger.warning("Could not save storage state: %s", e)

    def _is_session_error(self, status: int, text: str = "") -> bool:
        """Return True if HTTP status or body indicates an expired/invalid session."""
        if status in (401, 403):
            return True
        low = text.lower()
        if "unauthorized" in low or "access denied" in low:
            return True
        if "security validation for this page is invalid" in low:
            return True
        if "login.live.com" in low or "login.srf" in low:
            return True
        return False

    async def _prompt_login(self):
        """Prompt user to sign in using an interactive browser window."""
        print("\n" + "=" * 60)
        print("Microsoft Lists: Login or session refresh required.")
        print("Opening browser for you to sign in to your Microsoft Account...")
        print("=" * 60 + "\n")
        if self._context:
            await self._context.close()

        self._context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.session_dir.resolve()),
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        self._page = await self._context.new_page()
        await self._page.goto(self.list_url, wait_until="load")

        print("Waiting for login to complete... (navigate to list)")
        await self._page.wait_for_url(
            lambda url: "lists.live.com" in url and "login.live.com" not in url,
            timeout=300000,
        )
        await self._page.wait_for_timeout(3000)
        await self._save_storage_state()
        await self._init_session_tokens()
        print("Successfully authenticated and session saved!\n")

    async def __aenter__(self) -> "PersonalListsClient":
        try:
            from playwright.async_api import async_playwright
        except ImportError as err:
            raise RuntimeError(
                "Microsoft Lists integration requires 'playwright'. "
                "Install with: pip install playwright && playwright install chromium"
            ) from err

        self._playwright = await async_playwright().start()
        self.session_dir.mkdir(parents=True, exist_ok=True)

        if self.force_login:
            if self.state_file.exists():
                self.state_file.unlink(missing_ok=True)
            await self._prompt_login()
        else:
            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.session_dir.resolve()),
                headless=True,
                args=["--disable-blink-features=AutomationControlled"],
            )
            await self._restore_storage_state()
            self._page = await self._context.new_page()

            is_authed = await self._check_auth()
            if not is_authed:
                # Try headless navigation first to allow silent SSO / cookie refresh
                try:
                    await self._page.goto(
                        self.list_url, wait_until="domcontentloaded", timeout=15000
                    )
                    await self._page.wait_for_timeout(2000)
                    if (
                        "login.live.com" not in self._page.url
                        and "lists.live.com" in self._page.url
                    ):
                        is_authed = await self._check_auth()
                        if is_authed:
                            await self._save_storage_state()
                except Exception:
                    is_authed = False

            if not is_authed:
                await self._prompt_login()
            else:
                await self._init_session_tokens()

        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._context:
            await self._save_storage_state()
            await self._context.close()
        if self._playwright:
            await self._playwright.stop()

    async def _check_auth(self) -> bool:
        """Check if current session is authorized against the list API."""
        try:
            resp = await self._page.request.get(
                f"{self.api_list}?$select=Id,Title",
                headers={"Accept": "application/json;odata=nometadata"},
            )
            if resp.status != 200:
                return False
            text = await resp.text()
            return not self._is_session_error(resp.status, text)
        except Exception:
            return False

    async def _init_session_tokens(self) -> bool:
        """Fetch X-RequestDigest form token for write operations."""
        try:
            resp = await self._page.request.post(
                f"{self.base_site}/_api/contextinfo",
                headers={"Accept": "application/json;odata=nometadata"},
            )
            if resp.status == 200:
                data = await resp.json()
                self._request_digest = data.get("FormDigestValue")
                return True
            else:
                logger.warning("Failed to obtain FormDigestValue: %s", resp.status)
                return False
        except Exception as e:
            logger.warning("Error fetching FormDigestValue: %s", e)
            return False

    def _get_headers(self, merge: bool = False) -> dict[str, str]:
        headers = {
            "Accept": "application/json;odata=nometadata",
            "Content-Type": "application/json;odata=nometadata",
        }
        if self._request_digest:
            headers["X-RequestDigest"] = self._request_digest
        if merge:
            headers["X-HTTP-Method"] = "MERGE"
            headers["If-Match"] = "*"
        return headers

    async def _send_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        data: Any = None,
    ) -> tuple[Any, str]:
        """Send an API request, prompting for re-login and retrying once if session error occurs."""
        if not self._request_digest and method.upper() == "POST":
            await self._init_session_tokens()

        req_headers = dict(headers or {})
        resp = await self._page.request.fetch(
            url,
            method=method,
            headers=req_headers,
            data=data,
        )
        text = await resp.text()

        if self._is_session_error(resp.status, text):
            logger.warning("Session error (HTTP %s). Triggering re-login...", resp.status)
            await self._prompt_login()
            if method.upper() == "POST":
                is_merge = req_headers.get("X-HTTP-Method") == "MERGE"
                req_headers = self._get_headers(merge=is_merge)
            resp = await self._page.request.fetch(
                url,
                method=method,
                headers=req_headers,
                data=data,
            )
            text = await resp.text()

        return resp, text

    async def resolve_fields(self) -> dict[str, str]:
        """Fetch list field definitions and map display names to internal names."""
        if self._field_map:
            return self._field_map

        fields_query = "$select=Title,InternalName,EntityPropertyName,TypeAsString,Hidden"
        url = f"{self.api_list}/Fields?{fields_query}"
        resp, text = await self._send_request(
            "GET",
            url,
            headers={"Accept": "application/json;odata=nometadata"},
        )
        if resp.status != 200:
            raise RuntimeError(f"Failed to fetch fields (HTTP {resp.status}): {text}")

        data = json.loads(text)
        self._field_map = normalize_field_map(data.get("value", []))
        logger.info("Resolved list fields: %s", self._field_map)
        return self._field_map

    async def find_item_by_cnr(self, cnr: str) -> dict[str, Any] | None:
        """Find an existing list item matching the CNR number."""
        fields = await self.resolve_fields()
        cnr_field = lookup_field(
            fields, ["cnr no", "cnr number", "cnr_no", "cnrno", "cnr"], "CNR_x0020_No"
        )

        query_url = f"{self.api_list}/items?$filter={cnr_field} eq '{cnr}'&$top=1"
        resp, text = await self._send_request(
            "GET",
            query_url,
            headers={"Accept": "application/json;odata=nometadata"},
        )
        if resp.status == 200:
            data = json.loads(text)
            items = data.get("value", [])
            return items[0] if items else None
        return None

    async def add_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a new item in the Microsoft List."""
        resp, text = await self._send_request(
            "POST",
            f"{self.api_list}/items",
            headers=self._get_headers(),
            data=payload,
        )
        if resp.status not in (200, 201):
            raise RuntimeError(f"Failed to create list item (HTTP {resp.status}): {text}")
        return json.loads(text)

    async def update_item(self, item_id: int, payload: dict[str, Any]):
        """Update an existing item in the Microsoft List."""
        resp, text = await self._send_request(
            "POST",
            f"{self.api_list}/items({item_id})",
            headers=self._get_headers(merge=True),
            data=payload,
        )
        if resp.status not in (200, 204):
            raise RuntimeError(f"Failed to update list item {item_id} (HTTP {resp.status}): {text}")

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

        # Invalidate cached field map so next resolve_fields() reloads columns
        self._field_map = {}
        return json.loads(text)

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
        """Upsert a case hearing record into the Microsoft List.

        Returns 'created', 'updated', or 'unchanged'.
        """
        field_map = await self.resolve_fields()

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
        k_court = lookup_field(
            field_map, ["court complex", "court", "court name", "complex"], "Court"
        )
        k_stage = lookup_field(field_map, ["case stage", "stage"], "Case_x0020_Stage")
        k_type = lookup_field(field_map, ["case type", "type"], "Case_x0020_Type")
        k_judge = lookup_field(
            field_map,
            ["court number and judge", "judge"],
            "Court_x0020_Number_x0020_and_x0020_Judge",
        )
        k_reg = lookup_field(
            field_map, ["registration number", "reg no"], "Registration_x0020_Number"
        )
        k_state = lookup_field(field_map, ["state"], "State")
        k_dist = lookup_field(field_map, ["district"], "District")
        k_est = lookup_field(field_map, ["establishment"], "Establishment")

        # Format date as YYYY-MM-DD date-only string
        date_str: str | None = None
        if next_hearing_date:
            if isinstance(next_hearing_date, (datetime, date)):
                date_str = next_hearing_date.strftime("%Y-%m-%d")
            else:
                s = str(next_hearing_date).strip()
                date_str = s[:10] if len(s) >= 10 and s[4] == "-" else s

        payload: dict[str, Any] = {
            k_case_no: case_no,
            k_cnr: cnr,
            k_court: court_name,
        }
        # If title is supplied, write it to primary Title; otherwise write parties
        payload[k_title] = title if title else parties
        if k_parties != k_title:
            payload[k_parties] = parties

        if date_str is not None:
            payload[k_hearing] = date_str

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


async def _standalone_test():
    test_url = "https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e%5Ff5b969a95d74bb55"
    print("Testing Microsoft Lists connection...")
    async with PersonalListsClient(list_url=test_url) as client:
        fields = await client.resolve_fields()
        print("\nDiscovered Column Mapping:")
        for k in ["parties", "next hearing", "case no", "cnr no", "court", "title"]:
            print(f"  - '{k}' -> '{fields.get(k, '<not found>')}'")

        print("\nAttempting test upsert...")
        status = await client.upsert_hearing(
            cnr="MHDD01TEST0001",
            case_no="TEST/1/2026",
            parties="Test Petitioner vs Test Respondent",
            next_hearing_date=date(2026, 12, 1),
            court_name="Dindoshi, City Civil Court",
        )
        print(f"Test upsert result: {status}")


if __name__ == "__main__":
    asyncio.run(_standalone_test())
