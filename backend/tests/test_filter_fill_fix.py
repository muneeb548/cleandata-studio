"""Keep or remove rows, fill down and fix broken characters."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.errors import AppError
from app.main import app
from app.schemas.operations import FillDown, FilterRows, FixText
from app.services import operations as ops
from app.services import profiling, quick_clean

pytest.importorskip("ftfy")


def values(series):
    return [None if pd.isna(v) else v for v in series.tolist()]


def filt(df, *rules, **params):
    return ops.run_operation(df, FilterRows(type="filter_rows", rules=list(rules), **params))


ORDERS = (
    "order_id,customer,email,status,country,amount\n"
    "1,Ali,ali@shop.com,Paid,PK,100\n"
    "2,Test User,test@example.com,paid,US,5\n"
    "3,Sara,sara@shop.com, Cancelled ,UK,250\n"
    "4,John,john-at-mail,Paid,US,abc\n"
    "5,Maria,,Refunded,ES,9000\n"
)


# ----------------------------------------------------------------- keep or remove rows

def test_remove_rows_with_listed_values_ignoring_case_and_spaces(frame):
    res = filt(frame(ORDERS), {"column": "status", "check": "is_one_of", "values": ["cancelled", "refunded"]})
    assert values(res.df["order_id"]) == ["1", "2", "4"]
    assert res.rows_removed == 2 and res.details["removed_index"] == [2, 4]
    assert 'Removed 2 rows where "status" is one of "cancelled", "refunded".' == res.summary
    assert ops.is_destructive(FilterRows(type="filter_rows", rules=[{"column": "status", "check": "missing"}]))


def test_keep_only_rows_of_one_country(frame):
    res = filt(frame(ORDERS), {"column": "country", "check": "is_one_of", "values": ["US"]}, action="keep")
    assert values(res.df["order_id"]) == ["2", "4"]
    assert res.rows_removed == 3 and res.summary.startswith("Kept 2 rows")


def test_contains_and_any_or_all(frame):
    df = frame(ORDERS)
    test_rows = {"column": "email", "check": "contains", "values": ["@example.com"]}
    us = {"column": "country", "check": "is_one_of", "values": ["us"]}
    assert values(filt(df, test_rows, us).df["order_id"]) == ["1", "3", "5"]               # any
    assert values(filt(df, test_rows, us, match="all").df["order_id"]) == ["1", "3", "4", "5"]  # all


def test_case_sensitive_match(frame):
    res = filt(frame(ORDERS), {"column": "status", "check": "is_one_of", "values": ["paid"], "ignore_case": False})
    assert values(res.df["order_id"]) == ["1", "3", "4", "5"]


def test_reuses_review_checks(frame):
    df = frame(ORDERS)
    assert values(filt(df, {"column": "email", "check": "missing"}).df["order_id"]) == ["1", "2", "3", "4"]
    assert values(filt(df, {"column": "email", "check": "not_missing"}, action="remove").df["order_id"]) == ["5"]
    assert values(filt(df, {"column": "email", "check": "invalid_email"}).df["order_id"]) == ["1", "2", "3", "5"]
    assert values(filt(df, {"column": "amount", "check": "not_number"}).df["order_id"]) == ["1", "2", "3", "5"]
    res = filt(df, {"column": "amount", "check": "out_of_range", "min": "10", "max": "1000"})
    assert values(res.df["order_id"]) == ["1", "3", "4"]  # "abc" is left to "not a number"
    assert '"amount" is 10 to 1000' in res.summary


def test_nothing_matches_changes_nothing(frame):
    res = filt(frame(ORDERS), {"column": "status", "check": "is_one_of", "values": ["Lost"]})
    assert not res.changed and "nothing was removed" in res.summary


def test_removing_every_row_is_blocked(frame):
    res = filt(frame(ORDERS), {"column": "order_id", "check": "not_missing"})
    assert res.blocked and "Every row would be removed" in res.blocked


def test_empty_value_list_is_refused(frame):
    with pytest.raises(AppError) as err:
        filt(frame(ORDERS), {"column": "status", "check": "is_one_of", "values": ["  "]})
    assert err.value.code == "no_values"


def test_unknown_column_and_bad_check_are_refused(frame):
    with pytest.raises(AppError):
        filt(frame(ORDERS), {"column": "nope", "check": "missing"})
    with pytest.raises(ValidationError):
        FilterRows(type="filter_rows", rules=[{"column": "status", "check": "duplicate_value"}])


# ----------------------------------------------------------------- fill down

REPORT = "region,city,sales\nNorth,Lahore,10\n,Islamabad,20\n,,30\nSouth,Karachi,\n,Quetta,5\n"


def test_fill_down_fills_group_labels(frame):
    df = frame("note,region,sales\n,North,10\n,,20\nx,South,30\n,,5\n")
    res = ops.run_operation(df, FillDown(type="fill_down", columns=["region", "note"]))
    assert values(res.df["region"]) == ["North", "North", "South", "South"]
    assert values(res.df["note"]) == [None, None, "x", "x"]
    assert res.cells_changed == 3
    assert any("no value above" in w for w in res.warnings)
    assert res.df["region"].dtype == df["region"].dtype


def test_fill_down_only_selected_columns(frame):
    res = ops.run_operation(frame(REPORT), FillDown(type="fill_down", columns=["region"]))
    assert values(res.df["region"]) == ["North", "North", "North", "South", "South"]
    assert values(res.df["city"]) == ["Lahore", "Islamabad", None, "Karachi", "Quetta"]
    assert not ops.is_destructive(FillDown(type="fill_down", columns=["region"]))


def test_fill_down_with_nothing_to_fill(frame):
    res = ops.run_operation(frame("a,b\n1,2\n3,4\n"), FillDown(type="fill_down", columns=["a"]))
    assert not res.changed


def test_fill_down_needs_columns(frame):
    with pytest.raises(AppError):
        ops.run_operation(frame(REPORT), FillDown(type="fill_down", columns=[]))


# ----------------------------------------------------------------- fix broken characters

def test_fix_text_repairs_mojibake_spaces_and_html(frame):
    df = frame(
        "name,city,note\n"
        "JosÃ© MÃ¼ller,SÃ£o Paulo,Tom &amp; Jerry\n"
        "Zoë Smith,Zürich,ok​\n"
        "Ali,لاہور,“quoted”\n"
        "​,東京,plain\n"
    )
    res = ops.run_operation(df, FixText(type="fix_text"))
    assert values(res.df["name"]) == ["José Müller", "Zoë Smith", "Ali", None]
    assert values(res.df["city"]) == ["São Paulo", "Zürich", "لاہور", "東京"]
    assert values(res.df["note"]) == ["Tom & Jerry", "ok", "“quoted”", "plain"]
    assert res.cells_changed == 6 and "invisible characters" in res.summary


def test_fix_text_keeps_correct_text_from_every_language():
    words = ["Dvořák", "SÃO PAULO", "naïve", "Москва", "लाहौर", "می‌خواهم", "👨‍👩‍👧", "AT&T", "R&D <b>"]
    assert [ops.fix_text_value(w) for w in words] == words


def test_fix_text_html_option(frame):
    df = frame("note\nTom &amp; Jerry\n")
    res = ops.run_operation(df, FixText(type="fix_text", columns=["note"], html_entities=False))
    assert not res.changed


def test_fix_text_refuses_non_text_columns(frame):
    df = frame("a\n1\n")
    df["a"] = pd.to_numeric(df["a"])
    with pytest.raises(AppError):
        ops.run_operation(df, FixText(type="fix_text", columns=["a"]))


def test_broken_characters_are_detected_and_quick_clean_fixes_them(frame):
    df = frame("name,city\nJosÃ© ,Lahore\nAli,SÃ£o Paulo\nSara,Karachi\n")
    issues = {i["id"]: i for i in profiling.detect_issues(df)}
    assert issues["encoding:name"]["suggested_operation"] == "fix_text"
    assert issues["encoding:name"]["example"] == "JosÃ© "
    assert "encoding:city" in issues
    plan = quick_clean.plan(df)
    first = plan["steps"][0]
    assert first["operation"]["type"] == "fix_text" and first["selected"]
    clean = profiling.detect_issues(frame("name\nJosé\nZoë\n"))
    assert not any(i["id"].startswith("encoding:") for i in clean)


# ----------------------------------------------------------------- over HTTP

client = TestClient(app)


def test_new_operations_over_http():
    r = client.post("/api/upload", params={"filename": "orders.csv"}, content=ORDERS.encode(),
                    headers={"Content-Type": "application/octet-stream"})
    h = {"X-Session-Id": r.json()["session_id"]}
    op = {"type": "filter_rows", "rules": [{"column": "email", "check": "contains", "values": ["example.com"]}]}
    p = client.post("/api/operations/preview", json={"operation": op}, headers=h)
    assert p.status_code == 200, p.text
    assert p.json()["destructive"] and p.json()["changes"]["removed_rows"]["row_numbers"] == [2]
    no_token = client.post("/api/operations/apply", json={"operation": op}, headers=h)
    assert no_token.status_code != 200
    a = client.post("/api/operations/apply", json={"operation": op, "preview_token": p.json()["preview_token"]}, headers=h)
    assert a.status_code == 200, a.text
    assert client.get("/api/session", headers=h).json()["current_shape"]["rows"] == 4
    everything = {"type": "filter_rows", "rules": [{"column": "order_id", "check": "not_missing"}]}
    p = client.post("/api/operations/preview", json={"operation": everything}, headers=h).json()
    assert p["blocked"]
    catalog = {o["type"]: o for o in client.get("/api/operations").json()}
    assert catalog["filter_rows"]["may_remove_data"] and not catalog["fill_down"]["may_remove_data"]
    assert catalog["fix_text"]["label"] == "Fix broken characters"
