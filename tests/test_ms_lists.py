import pytest

from bharat_courts.integrations.ms_lists import (
    lookup_field,
    normalize_field_map,
    parse_lists_url,
)


def test_parse_lists_url_valid():
    url = "https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e%5Ff5b969a95d74bb55"
    guid, user_id = parse_lists_url(url)
    assert guid == "2448d690-8f6a-4d75-af37-cc138991094e"
    assert user_id == "f5b969a95d74bb55"


def test_parse_lists_url_with_dashes():
    url = "https://lists.live.com/?listId=2448d690-8f6a-4d75-af37-cc138991094e_f5b969a95d74bb55"
    guid, user_id = parse_lists_url(url)
    assert guid == "2448d690-8f6a-4d75-af37-cc138991094e"
    assert user_id == "f5b969a95d74bb55"


def test_parse_lists_url_invalid():
    with pytest.raises(ValueError):
        parse_lists_url("https://lists.live.com/?listId=invalid")


def test_normalize_field_map():
    raw_fields = [
        {
            "Title": "Title",
            "InternalName": "Title",
            "EntityPropertyName": "Title",
            "TypeAsString": "Text",
        },
        {
            "Title": "Parties",
            "InternalName": "LinkTitle",
            "EntityPropertyName": "LinkTitle",
            "TypeAsString": "Computed",
        },
        {
            "Title": "Next Hearing",
            "InternalName": "Date",
            "EntityPropertyName": "Date",
            "TypeAsString": "DateTime",
        },
        {
            "Title": "Case No",
            "InternalName": "PartyName",
            "EntityPropertyName": "PartyName",
            "TypeAsString": "Text",
        },
        {
            "Title": "CNR No",
            "InternalName": "CNRNo",
            "EntityPropertyName": "CNRNo",
            "TypeAsString": "Text",
        },
        {
            "Title": "Court",
            "InternalName": "Court",
            "EntityPropertyName": "Court",
            "TypeAsString": "Text",
        },
    ]
    mapping = normalize_field_map(raw_fields)
    assert mapping["parties"] == "Title"
    assert mapping["next hearing"] == "Date"
    assert mapping["case no"] == "PartyName"
    assert mapping["cnr no"] == "CNRNo"
    assert mapping["court"] == "Court"


def test_lookup_field():
    field_map = {
        "title": "Title",
        "next hearing": "Next_x0020_Hearing",
        "case no": "Case_x0020_No",
        "cnr no": "CNR_x0020_No",
        "court": "Court",
    }
    assert lookup_field(field_map, ["parties", "title"], "Title") == "Title"
    assert (
        lookup_field(field_map, ["next hearing", "next hearing date"], "fallback")
        == "Next_x0020_Hearing"
    )
    assert lookup_field(field_map, ["case no", "case number"], "fallback") == "Case_x0020_No"
    assert lookup_field(field_map, ["cnr no", "cnr"], "fallback") == "CNR_x0020_No"
    assert lookup_field(field_map, ["court"], "fallback") == "Court"
    assert lookup_field(field_map, ["nonexistent"], "fallback") == "fallback"


def test_personal_lists_client_init():
    from bharat_courts.integrations.ms_lists import PersonalListsClient

    url = "https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e%5Ff5b969a95d74bb55"
    client = PersonalListsClient(list_url=url, force_login=True)
    assert client.force_login is True
    assert client.list_guid == "2448d690-8f6a-4d75-af37-cc138991094e"
    assert client.user_id == "f5b969a95d74bb55"
    assert client.state_file.name == "storage_state.json"
    assert client._is_session_error(401) is True
    assert client._is_session_error(403) is True
    assert client._is_session_error(200, "Unauthorized error") is True
    assert client._is_session_error(200, "Redirect to login.live.com") is True
    assert client._is_session_error(200, "Success") is False


@pytest.mark.asyncio
async def test_ensure_columns_creates_missing_fields():
    from unittest.mock import AsyncMock

    from bharat_courts.integrations.ms_lists import PersonalListsClient

    url = "https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e%5Ff5b969a95d74bb55"
    client = PersonalListsClient(list_url=url)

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


@pytest.mark.asyncio
async def test_upsert_hearing_with_title_and_metadata():
    from unittest.mock import AsyncMock

    from bharat_courts.integrations.ms_lists import PersonalListsClient

    url = "https://lists.live.com/?listId=2448d6908f6a4d75af37cc138991094e%5Ff5b969a95d74bb55"
    client = PersonalListsClient(list_url=url)

    field_map = {
        "title": "Title",
        "parties": "Parties",
        "case no": "Case_x0020_No",
        "cnr no": "CNR_x0020_No",
        "court": "Court",
        "next hearing": "Next_x0020_Hearing",
        "case stage": "Case_x0020_Stage",
        "case type": "Case_x0020_Type",
        "court number and judge": "Court_x0020_Number_x0020_and_x0020_Judge",
        "registration number": "Registration_x0020_Number",
        "state": "State",
        "district": "District",
        "establishment": "Establishment",
    }
    client.resolve_fields = AsyncMock(return_value=field_map)
    client.find_item_by_cnr = AsyncMock(return_value=None)
    client.add_item = AsyncMock(return_value={"Id": 123})

    status = await client.upsert_hearing(
        cnr="MHMM01001",
        case_no="CC/101/2024",
        parties="State vs John",
        next_hearing_date="2026-12-01",
        court_name="Borivali Court",
        title="MM-Bvi | CC/101 | Hearing | State vs John",
        case_stage="Hearing",
        case_type="CC",
        court_number_and_judge="1-Judge",
        registration_number="REG101",
        state="Maharashtra",
        district="Mumbai",
        establishment="1",
    )
    assert status == "created"
    client.add_item.assert_called_once()
    payload = client.add_item.call_args[0][0]
    assert payload["Title"] == "MM-Bvi | CC/101 | Hearing | State vs John"
    assert payload["Parties"] == "State vs John"
    assert payload["Case_x0020_Stage"] == "Hearing"
    assert payload["State"] == "Maharashtra"
