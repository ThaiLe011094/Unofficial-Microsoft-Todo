from plan_chat.graph.mappers import (
    build_due_date_time,
    build_task_payload,
    parse_due_date_time,
    parse_graph_timestamp,
    parse_task_notes,
)


def test_build_due_date_time_shape():
    obj = build_due_date_time("2026-11-22", tz_name="America/New_York")
    assert obj == {"dateTime": "2026-11-22T00:00:00.0000000", "timeZone": "America/New_York"}


def test_build_due_date_time_defaults_to_local_timezone():
    assert build_due_date_time("2026-11-22")["timeZone"]


def test_utc_due_date_is_converted_to_local_day():
    # What Graph actually returns for a task due Dec 17 created in UTC+7.
    obj = {"dateTime": "2021-12-16T17:00:00.0000000", "timeZone": "UTC"}
    assert parse_due_date_time(obj, local_tz_name="Asia/Ho_Chi_Minh") == "2021-12-17"
    # ...and the same convention west of UTC: midnight PST is 08:00 UTC the same day.
    obj = {"dateTime": "2021-12-17T08:00:00.0000000", "timeZone": "UTC"}
    assert parse_due_date_time(obj, local_tz_name="America/Los_Angeles") == "2021-12-17"


def test_round_trip_in_local_zone():
    for zone in ("Europe/London", "Asia/Ho_Chi_Minh", "America/Chicago"):
        obj = build_due_date_time("2026-11-22", tz_name=zone)
        assert parse_due_date_time(obj, local_tz_name=zone) == "2026-11-22"


def test_round_trip_across_dst_boundary():
    # DST ends in the US on 2026-11-01; day-granularity dates must still round-trip.
    for date_str in ("2026-10-31", "2026-11-01", "2026-11-02"):
        obj = build_due_date_time(date_str, tz_name="America/Chicago")
        assert parse_due_date_time(obj, local_tz_name="America/Chicago") == date_str


def test_unknown_zone_name_falls_back_to_raw_date():
    obj = {"dateTime": "2026-11-22T00:00:00.0000000", "timeZone": "SE Asia Standard Time"}
    assert parse_due_date_time(obj, local_tz_name="Asia/Ho_Chi_Minh") == "2026-11-22"


def test_parse_handles_missing_object():
    assert parse_due_date_time(None) is None
    assert parse_due_date_time({}) is None


def test_parse_graph_timestamp_string_and_object():
    assert parse_graph_timestamp("2021-12-16T03:57:14.5226374Z") == "2021-12-16T03:57:14.522637+00:00"
    completed = {"dateTime": "2021-12-17T00:00:00.0000000", "timeZone": "UTC"}
    assert parse_graph_timestamp(completed) == "2021-12-17T00:00:00+00:00"
    assert parse_graph_timestamp(None) is None


def test_parse_task_notes():
    assert parse_task_notes({"content": "  2 litres \n", "contentType": "text"}) == "2 litres"
    assert parse_task_notes({"content": "", "contentType": "text"}) is None
    assert parse_task_notes(None) is None


def test_create_payload_only_sends_what_is_set():
    payload = build_task_payload("Buy milk")
    assert payload == {"title": "Buy milk", "status": "notStarted", "importance": "normal"}


def test_update_payload_sends_explicit_clears():
    payload = build_task_payload("Buy milk", for_update=True)
    assert payload["body"] == {"content": "", "contentType": "text"}
    assert payload["dueDateTime"] is None


def test_payload_never_embeds_hidden_markers_in_notes():
    payload = build_task_payload("Buy milk", notes="2 litres", due_date="2026-12-02", importance="high")
    assert payload["body"]["content"] == "2 litres"
    assert payload["importance"] == "high"
    assert payload["dueDateTime"]["dateTime"] == "2026-12-02T00:00:00.0000000"
