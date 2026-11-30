import asyncio
import csv
import os
import re
from dataclasses import dataclass

from bharat_courts import DistrictCourtClient
from bharat_courts.captcha.ocr import OCRCaptchaSolver
from bharat_courts.districtcourts.config_db import CourtCaseConfigDB
from bharat_courts.districtcourts.parser import parse_complex_value
from bharat_courts.integrations.ms_lists import PersonalListsClient

LIST_URL = "https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e%5Ff5b969a95d74bb55"
FORCE_LOGIN = os.getenv("MS_LISTS_FORCE_LOGIN", "").lower() in ("1", "true", "yes")
CSV_OUTPUT_PATH = os.getenv("CSV_OUTPUT_PATH", "found_cases.csv")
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


def save_cases_to_csv(cases: list[dict[str, str]], file_path: str = CSV_OUTPUT_PATH) -> None:
    """Save found cases to a CSV file."""
    with open(file_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for row in cases:
            writer.writerow(row)


@dataclass
class ResolvedCourt:
    raw_target: str
    state_name: str
    state_code: str
    dist_name: str
    dist_code: str
    complex_name: str
    complex_code: str
    est_codes: list[str]
    needs_establishment: bool
    short_name: str = ""


@dataclass
class UnresolvedCourt:
    raw_target: str
    failure_level: str  # "State" | "District" | "Court Complex" | "Format Error"
    attempted_query: str
    available_options: list[str]


def normalize(s: str) -> str:
    """Normalize string for fuzzy comparison."""
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[,\.\-_/]+", " ", s)
    return " ".join(s.split())


def parse_target_line(line: str) -> tuple[str, str, str] | None:
    """Parse 'State - District - Court Complex' line into 3 parts."""
    parts = [p.strip() for p in line.split(" - ")]
    if len(parts) == 3 and all(parts):
        return parts[0], parts[1], parts[2]
    return None


def find_match(target: str, candidates: dict[str, str]) -> tuple[str, str] | None:
    """Find matching (code, name) in candidates dict {code: name}.

    Tries:
    1. Exact normalized match
    2. Substring containment match (target in candidate or candidate in target)
    """
    target_norm = normalize(target)
    if not target_norm:
        return None

    # 1. Exact normalized match
    for code, name in candidates.items():
        if normalize(name) == target_norm:
            return code, name

    # 2. Substring containment match
    for code, name in candidates.items():
        cand_norm = normalize(name)
        if target_norm in cand_norm or cand_norm in target_norm:
            return code, name

    return None


async def resolve_court_targets(
    client: DistrictCourtClient,
    targets: list[str] | dict[str, str] | list[tuple[str, str]],
) -> tuple[list[ResolvedCourt], list[UnresolvedCourt]]:
    """Resolve a list or mapping of 'State - District - Court Complex' strings into codes."""
    cached_states: dict[str, str] = {}
    cached_districts: dict[str, dict[str, str]] = {}
    cached_complexes: dict[tuple[str, str], dict[str, str]] = {}

    resolved: list[ResolvedCourt] = []
    unresolved: list[UnresolvedCourt] = []

    target_items: list[tuple[str, str]] = []
    if isinstance(targets, dict):
        target_items = list(targets.items())
    else:
        for t in targets:
            if isinstance(t, tuple):
                target_items.append(t)
            elif isinstance(t, str):
                m = re.search(r"\s*\(([^)]+)\)\s*$", t)
                if m:
                    target_items.append((t[: m.start()].strip(), m.group(1).strip()))
                else:
                    target_items.append((t, ""))

    for raw, short_name in target_items:
        parsed = parse_target_line(raw)
        if not parsed:
            unresolved.append(
                UnresolvedCourt(
                    raw_target=raw,
                    failure_level="Format Error",
                    attempted_query=raw,
                    available_options=[],
                )
            )
            continue

        state_query, dist_query, complex_query = parsed

        # 1. State resolution
        if not cached_states:
            cached_states = await client.list_states()

        state_match = find_match(state_query, cached_states)
        if not state_match:
            unresolved.append(
                UnresolvedCourt(
                    raw_target=raw,
                    failure_level="State",
                    attempted_query=state_query,
                    available_options=list(cached_states.values()),
                )
            )
            continue
        state_code, state_name = state_match

        # 2. District resolution
        if state_code not in cached_districts:
            cached_districts[state_code] = await client.list_districts(state_code)

        districts = cached_districts[state_code]
        dist_match = find_match(dist_query, districts)
        if not dist_match:
            unresolved.append(
                UnresolvedCourt(
                    raw_target=raw,
                    failure_level="District",
                    attempted_query=dist_query,
                    available_options=list(districts.values()),
                )
            )
            continue
        dist_code, dist_name = dist_match

        # 3. Complex resolution
        comp_key = (state_code, dist_code)
        if comp_key not in cached_complexes:
            cached_complexes[comp_key] = await client.list_complexes(state_code, dist_code)

        complexes = cached_complexes[comp_key]
        comp_match = find_match(complex_query, complexes)
        if not comp_match:
            unresolved.append(
                UnresolvedCourt(
                    raw_target=raw,
                    failure_level="Court Complex",
                    attempted_query=complex_query,
                    available_options=list(complexes.values()),
                )
            )
            continue
        complex_val, complex_name = comp_match

        # Parse complex value
        complex_code, est_codes, needs_est = parse_complex_value(complex_val)
        if needs_est and not est_codes:
            try:
                establishments = await client.list_establishments(
                    state_code, dist_code, complex_code
                )
                est_codes = list(establishments.keys())
            except Exception:
                est_codes = []
        elif not needs_est:
            est_codes = []

        resolved.append(
            ResolvedCourt(
                raw_target=raw,
                state_name=state_name,
                state_code=state_code,
                dist_name=dist_name,
                dist_code=dist_code,
                complex_name=complex_name,
                complex_code=complex_code,
                est_codes=est_codes,
                needs_establishment=needs_est,
                short_name=short_name,
            )
        )

    return resolved, unresolved


COURT_TARGETS: dict[str, str] = {
    "Uttar Pradesh - Gorakhpur - Gorakhpur District Court Complex": "DC-Gkp",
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

ADVOCATE_NAME = "Kaushik and Co"
STATUS_FILTER = "Pending"


async def scan_resolved_courts(
    client: DistrictCourtClient,
    lists_client: PersonalListsClient | None,
    resolved_courts: list[ResolvedCourt],
    advocate_name: str,
    status_filter: str = "Pending",
    csv_path: str | None = CSV_OUTPUT_PATH,
    config_db: CourtCaseConfigDB | None = None,
) -> tuple[int, int]:
    """Scan all resolved courts for advocate cases and sync to Microsoft Lists and CSV."""
    if config_db is None:
        config_db = CourtCaseConfigDB()

    total_cases = 0
    scanned_count = 0
    seen_cnrs: set[str] = set()
    found_cases: list[dict[str, str]] = []

    if lists_client:
        auto_create = config_db.get_setting("ms_lists_auto_create_columns", "true").lower() in (
            "1",
            "true",
            "yes",
        )
        if auto_create and hasattr(lists_client, "ensure_columns"):
            try:
                await lists_client.ensure_columns()
            except Exception as ex:
                print(f"  Warning: failed to ensure MS Lists columns: {ex}")

    for court in resolved_courts:
        print(f"\n{'=' * 70}")
        court_label = (
            f"{court.complex_name} ({court.short_name})" if court.short_name else court.complex_name
        )
        print(f"Scanning: {court_label} ({court.dist_name}, {court.state_name})")
        est_desc = (
            f"{len(court.est_codes)} establishment(s): {court.est_codes}"
            if (court.needs_establishment and court.est_codes)
            else "none"
        )
        print(
            f"Codes: state={court.state_code}, dist={court.dist_code}, "
            f"complex={court.complex_code}, est={est_desc}"
        )
        print(f"{'=' * 70}")

        target_ests = court.est_codes if (court.needs_establishment and court.est_codes) else [""]

        court_had_success = False
        for est_code in target_ests:
            try:
                adv_cases = await client.case_status_by_advocate_name(
                    state_code=court.state_code,
                    dist_code=court.dist_code,
                    court_complex_code=court.complex_code,
                    est_code=est_code,
                    advocate_name=advocate_name,
                    status_filter=status_filter,
                )
                court_had_success = True
                est_label = f" (est: {est_code})" if est_code else ""
                court_display = (
                    f"{court.complex_name} ({court.short_name})"
                    if court.short_name
                    else court.complex_name
                )
                print(
                    f"Found {len(adv_cases)} {status_filter.lower()} case(s) in "
                    f"{court_display}{est_label}"
                )

                for c in adv_cases:
                    if c.cnr_number in seen_cnrs:
                        continue
                    seen_cnrs.add(c.cnr_number)
                    total_cases += 1

                    case_detail = None
                    try:
                        case_detail = await client.case_status_by_cnr(c.cnr_number)
                        hearing_date = case_detail.next_hearing_date or "Unknown"
                    except Exception as ex:
                        print(f"  Warning: failed to fetch details for CNR {c.cnr_number}: {ex}")
                        hearing_date = "Unknown"

                    parties = f"{c.petitioner} vs {c.respondent}"
                    court_tag = f"[{court.short_name}] " if court.short_name else ""
                    print(
                        f"  {court_tag}[{c.cnr_number}] {c.case_number}: {parties} "
                        f"(Next hearing: {hearing_date})"
                    )
                    stage = "Unknown"
                    c_type = "Unknown"
                    judge = "Unknown"
                    reg_no = "Unknown"
                    if case_detail:
                        raw_stage = getattr(case_detail, "case_stage", None)
                        if isinstance(raw_stage, str) and raw_stage:
                            stage = raw_stage
                        raw_type = getattr(case_detail, "case_type", None)
                        if isinstance(raw_type, str) and raw_type:
                            c_type = raw_type
                        raw_judge = getattr(case_detail, "court_number_and_judge", None)
                        if isinstance(raw_judge, str) and raw_judge:
                            judge = raw_judge
                        raw_reg = getattr(case_detail, "registration_number", None)
                        if isinstance(raw_reg, str) and raw_reg:
                            reg_no = raw_reg
                        if court.short_name:
                            print(f"    Court: {court.short_name}")
                        print(f"    Case Stage: {stage}")
                        print(f"    Case Type: {c_type}")
                        print(f"    Court Number & Judge: {judge}")
                        print(f"    Registration Number: {reg_no}")

                    court_complex_orig = court.complex_name or ""
                    court_complex_short = court.short_name or config_db.resolve_short_name(
                        "court_complex", court_complex_orig
                    )
                    case_no_orig = c.case_number or ""
                    case_no_short = config_db.resolve_short_name("case_number", case_no_orig)
                    stage_orig = stage
                    stage_short = (
                        config_db.resolve_short_name("case_stage", stage)
                        if stage != "Unknown"
                        else "Unknown"
                    )
                    judge_orig = judge
                    judge_short = (
                        config_db.resolve_short_name("court_number_and_judge", judge)
                        if judge != "Unknown"
                        else "Unknown"
                    )

                    case_payload = {
                        "state": court.state_name or "",
                        "district": court.dist_name or "",
                        "court_complex": court_complex_short,
                        "court_complex_orig": court_complex_orig,
                        "establishment": est_code or "",
                        "cnr_number": c.cnr_number or "",
                        "case_number": case_no_short,
                        "case_number_orig": case_no_orig,
                        "parties": parties,
                        "case_stage": stage_short,
                        "case_stage_orig": stage_orig,
                        "case_type": c_type,
                        "court_number_and_judge": judge_short,
                        "court_number_and_judge_orig": judge_orig,
                        "registration_number": reg_no,
                        "next_hearing_date": hearing_date,
                    }
                    title = config_db.format_title(case_payload)
                    case_payload["title"] = title
                    found_cases.append(case_payload)

                    if lists_client:
                        try:
                            sync_res = await lists_client.upsert_hearing(
                                cnr=c.cnr_number,
                                case_no=case_no_short or c.case_number,
                                parties=parties,
                                next_hearing_date=hearing_date
                                if hearing_date != "Unknown"
                                else None,
                                court_name=court_complex_short or court_complex_orig,
                                title=title,
                                case_stage=stage_short,
                                case_type=c_type,
                                court_number_and_judge=judge_short,
                                registration_number=reg_no,
                                state=court.state_name or "",
                                district=court.dist_name or "",
                                establishment=est_code or "",
                            )
                            print(f"    -> MS Lists: {sync_res}")
                        except Exception as ex:
                            print(f"    -> MS Lists sync error: {ex}")

            except Exception as e:
                print(f"Error querying {court.complex_name} (est: {est_code or 'none'}): {e}")

        if court_had_success:
            scanned_count += 1

    enable_csv = config_db.get_setting("enable_csv_export", "false").lower() in (
        "1",
        "true",
        "yes",
    )
    should_save = enable_csv or (csv_path is not None and csv_path != CSV_OUTPUT_PATH)
    target_csv_path = (
        csv_path
        if csv_path is not None
        else config_db.get_setting("csv_output_path", CSV_OUTPUT_PATH)
    )

    if should_save and target_csv_path:
        save_cases_to_csv(found_cases, target_csv_path)
        print(f"Saved {len(found_cases)} case(s) to {target_csv_path}")

    return total_cases, scanned_count


async def main():
    solver = OCRCaptchaSolver()
    config_db = CourtCaseConfigDB()
    list_url = os.getenv("MS_LISTS_URL") or config_db.get_setting("ms_lists_url") or LIST_URL

    async with PersonalListsClient(list_url=list_url, force_login=FORCE_LOGIN) as lists_client:
        async with DistrictCourtClient(captcha_solver=solver) as client:
            print(f"Phase 1: Resolving {len(COURT_TARGETS)} court hierarchy targets...")
            resolved, unresolved = await resolve_court_targets(client, COURT_TARGETS)

            print("\nResolution Results:")
            print(f"  Successfully matched: {len(resolved)} / {len(COURT_TARGETS)}")
            for r in resolved:
                short_tag = f" ({r.short_name})" if r.short_name else ""
                print(f"    [MATCHED] {r.state_name} > {r.dist_name} > {r.complex_name}{short_tag}")

            if unresolved:
                print(f"\n  Failed to match: {len(unresolved)} item(s):")
                for u in unresolved:
                    print(f"    [FAILED] {u.raw_target}")
                    print(f"      Level: {u.failure_level} (searched: '{u.attempted_query}')")
                    if u.available_options:
                        opts_preview = ", ".join(u.available_options[:10])
                        if len(u.available_options) > 10:
                            opts_preview += f", ... (+{len(u.available_options) - 10} more)"
                        print(f"      Available at this level: [{opts_preview}]")

            if not resolved:
                print("\nNo courts could be resolved. Exiting.")
                return

            print(
                f"\nPhase 2: Scanning {len(resolved)} court complexes "
                f"for advocate '{ADVOCATE_NAME}'..."
            )
            total_cases, scanned_count = await scan_resolved_courts(
                client=client,
                lists_client=lists_client,
                resolved_courts=resolved,
                advocate_name=ADVOCATE_NAME,
                status_filter=STATUS_FILTER,
                config_db=config_db,
            )

            print(f"\n{'=' * 70}")
            print("FINAL SUMMARY")
            print(f"{'=' * 70}")
            print(f"Targets configured:  {len(COURT_TARGETS)}")
            print(f"Matched and scanned: {scanned_count}")
            print(f"Unmatched targets:   {len(unresolved)}")
            print(f"Total cases found:   {total_cases}")
            if CSV_OUTPUT_PATH:
                print(f"CSV exported to:     {CSV_OUTPUT_PATH}")
            print(f"{'=' * 70}")


if __name__ == "__main__":
    asyncio.run(main())
