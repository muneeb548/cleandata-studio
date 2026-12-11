"""Split full names into title, first, middle, last name and suffix."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.errors import AppError
from app.main import app
from app.schemas.operations import SplitName
from app.services import operations as ops


def values(series):
    return [None if pd.isna(v) else v for v in series.tolist()]


def split(df, **params):
    return ops.run_operation(df, SplitName(type="split_name", column="name", **params))


LEADS = (
    "id,name,email\n"
    "1,Dr. Ahmed Raza Khan Jr.,a@x.com\n"
    '2,"Khan, Sara",s@x.com\n'
    "3,Ali,ali@x.com\n"
    "4,,none@x.com\n"
    "5,Ludwig van Beethoven,l@x.com\n"
    '6,"Bilal Ahmed, PhD",b@x.com\n'
)


@pytest.mark.parametrize("text, expected", [
    ("Dr. Ahmed Raza Khan Jr.", ("Dr.", "Ahmed", "Raza", "Khan", "Jr.")),
    ("Khan, Ahmed Raza", (None, "Ahmed", "Raza", "Khan", None)),
    ("Khan Jr., Ahmed", (None, "Ahmed", None, "Khan", "Jr.")),
    ("Ahmed Khan, PhD, CPA", (None, "Ahmed", None, "Khan", "PhD CPA")),
    ("Prof. Dr. Sara Ahmed", ("Prof. Dr.", "Sara", None, "Ahmed", None)),
    ("MR ALI KHAN", ("MR", "ALI", None, "KHAN", None)),
    ("Juan de la Cruz", (None, "Juan", None, "de la Cruz", None)),
    ("Muhammad bin Salman", (None, "Muhammad", None, "bin Salman", None)),
    ("J. R. R. Tolkien", (None, "J.", "R. R.", "Tolkien", None)),
    ("  ali   raza  ", (None, "ali", None, "raza", None)),
    ("Mary-Jane O'Neil", (None, "Mary-Jane", None, "O'Neil", None)),
    ("Ali", (None, "Ali", None, None, None)),
    ("Mr. Ali", ("Mr.", "Ali", None, None, None)),
    ("Dr.", (None, "Dr.", None, None, None)),  # a lone title is kept, not thrown away
    ("Ahmed III", (None, "Ahmed", None, None, "III")),
])
def test_parse_full_name(text, expected):
    parts = ops.parse_full_name(text)
    assert (parts["title"], parts["first"], parts["middle"], parts["last"], parts["suffix"]) == expected


def test_blank_names_give_nothing():
    assert ops.parse_full_name("") is None
    assert ops.parse_full_name(" , ") is None


def test_split_adds_five_columns_after_the_original(frame):
    res = split(frame(LEADS))
    assert list(res.df.columns) == ["id", "name", "Title", "First name", "Middle name", "Last name", "Suffix", "email"]
    assert values(res.df["Title"]) == ["Dr.", None, None, None, None, None]
    assert values(res.df["First name"]) == ["Ahmed", "Sara", "Ali", None, "Ludwig", "Bilal"]
    assert values(res.df["Middle name"]) == ["Raza", None, None, None, None, None]
    assert values(res.df["Last name"]) == ["Khan", "Khan", None, None, "van Beethoven", "Ahmed"]
    assert values(res.df["Suffix"]) == ["Jr.", None, None, None, None, "PhD"]
    assert res.cells_changed == 13
    assert res.details["added_columns"] == ["Title", "First name", "Middle name", "Last name", "Suffix"]
    assert any('1 name in "name" had only one word' in w for w in res.warnings)
    assert not ops.is_destructive(SplitName(type="split_name", column="name"))


def test_without_optional_columns_middle_joins_first_suffix_joins_last_title_is_dropped(frame):
    res = split(frame(LEADS), title_column=None, middle_column=None, suffix_column=None)
    assert list(res.df.columns) == ["id", "name", "First name", "Last name", "email"]
    assert values(res.df["First name"]) == ["Ahmed Raza", "Sara", "Ali", None, "Ludwig", "Bilal"]
    assert values(res.df["Last name"]) == ["Khan Jr.", "Khan", None, None, "van Beethoven", "Ahmed PhD"]
    assert any("Left out the title" in w and "1 name" in w for w in res.warnings)


def test_repeated_names_are_counted_per_row(frame):
    res = split(frame("name\nMr. Ali\nMr. Ali\nAli Khan\n"), title_column=None)
    assert values(res.df["First name"]) == ["Ali", "Ali", "Ali"]
    assert any("from 2 names" in w for w in res.warnings)
    assert any("2 names" in w and "only one word" in w for w in res.warnings)


def test_replace_original_can_reuse_its_name(frame):
    op = SplitName(type="split_name", column="name", first_column="name", keep_original=False,
                   title_column=None, middle_column=None, suffix_column=None)
    assert ops.is_destructive(op)
    res = ops.run_operation(frame("name,city\nAli Khan,Lahore\n"), op)
    assert list(res.df.columns) == ["name", "Last name", "city"]
    assert values(res.df["name"]) == ["Ali"]
    assert res.details["removed_columns"] == []


def test_remove_original(frame):
    res = split(frame("name,city\nAli Khan,Lahore\n"), keep_original=False)
    assert "name" not in res.df.columns
    assert res.details["removed_columns"] == ["name"]
    assert "Removed the original" in res.summary


def test_new_names_must_be_free_and_different(frame):
    with pytest.raises(AppError) as err:
        split(frame("name,Last name\nAli Khan,x\n"))
    assert err.value.code == "column_exists"
    with pytest.raises(ValidationError):
        SplitName(type="split_name", column="name", first_column="Name", last_column="Name")
    with pytest.raises(ValidationError):
        SplitName(type="split_name", column="name", first_column="  ")


def test_needs_a_text_column(frame):
    df = frame("name\n1\n2\n")
    df["name"] = pd.to_numeric(df["name"])
    with pytest.raises(AppError) as err:
        split(df)
    assert err.value.code == "not_text"


def test_split_name_over_http():
    client = TestClient(app)
    r = client.post("/api/upload", params={"filename": "leads.csv"}, content=LEADS.encode(),
                    headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 201, r.text
    h = {"X-Session-Id": r.json()["session_id"]}
    op = {"type": "split_name", "column": "name", "middle_column": None}
    p = client.post("/api/operations/preview", json={"operation": op}, headers=h)
    assert p.status_code == 200, p.text
    assert not p.json()["destructive"]
    a = client.post("/api/operations/apply", json={"operation": op}, headers=h)
    assert a.status_code == 200, a.text
    assert client.get("/api/session", headers=h).json()["current_shape"]["columns"] == 7
    catalog = {o["type"]: o for o in client.get("/api/operations").json()}
    assert catalog["split_name"]["label"] == "Split full names"
    assert catalog["split_name"]["may_remove_data"]
