from datetime import date

import pytest
from flask_jwt_extended import create_access_token

from test_shared_db_multitenancy_hr_module import app, _hr, BASE
from website import db, hr_celebrations
from website.models.Admin_models import Admin
from website.models.emp_detail_models import Employee


@pytest.fixture
def client(app, monkeypatch):
    monkeypatch.setattr(hr_celebrations, "today_ist", lambda: date(2026, 12, 31))
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = _hr(app, 1)["Authorization"]
    return client


def add_person(i, dob=None, doj=None, tenant=1, active=True, exited=False):
    name = f"Member {i}"
    email = f"person{i}@example.com"
    db.session.add(Admin(id=i, tenant_id=tenant, first_name=name, emp_id=f"X{i}", email=email,
                         circle="West", emp_type="Sales", is_active=active, is_exited=exited, doj=doj))
    if dob:
        db.session.add(Employee(admin_id=i, name=name, email=email, emp_id=f"X{i}", dob=dob,
                                designation="Lead", mobile="123", gender="X", marital_status="Single",
                                father_name="", mother_name="", nationality="", blood_group=""))


DASH = BASE + "/dashboard?celebrations=summary"
LIST = BASE + "/dashboard/celebrations"


def test_single_and_combined(client):
    assert client.get(DASH).json["celebrations"]["counts"]["all"] == 0
    birthday = date(1994, 12, 31)
    add_person(10, birthday, date(2022, 12, 31))
    add_person(11, birthday, tenant=2)
    add_person(12, birthday, active=False)
    add_person(13, birthday, exited=True)
    add_person(14, doj=date(2026, 12, 31))
    db.session.commit()
    res = client.get(DASH)
    result = res.json["celebrations"]
    assert result["counts"] == dict(all=1, birthday=1, anniversary=1)
    assert result["person"]["years"] == 4
    assert result["person"]["department"] == "Sales"
    assert b"1994" not in res.data
    assert client.get(LIST).json["items"] == [result["person"]]
    legacy = client.get(BASE + "/dashboard").json
    assert len(legacy["birthdays"]) == len(legacy["anniversaries"]) == 1


def test_multiple_and_pagination(client):
    for i in range(10, 22):
        add_person(i, date(1990, 12, 31))
    add_person(22, doj=date(2025, 12, 31))
    db.session.commit()
    result = client.get(DASH).json["celebrations"]
    assert result["counts"] == dict(all=13, birthday=12, anniversary=1)
    assert len(result["birthday"]) == 3 and len(result["anniversary"]) == 1
    assert "person" not in result and "email" not in result["birthday"][0]
    rows = client.get(LIST).json["items"]
    assert len(rows) == 10
    assert len({r["id"] for r in rows + client.get(LIST+"?page=2").json["items"]}) == 13
    assert client.get(LIST+"?kind=birthday&page=2").json["total"] == 12
    assert client.get(LIST+"?kind=anniversary").json["items"][0]["id"] == 22
    assert client.get(LIST+"?search=x18").json["total"] == 1


def test_upcoming(client):
    add_person(10, date(1990, 1, 7), date(2026, 1, 1))
    add_person(11, date(1990, 1, 8))
    add_person(12, date(1990, 12, 31))
    db.session.commit()
    rows = client.get(LIST+"?period=upcoming").json["items"]
    assert [r["date"] for r in rows] == ["2027-01-01", "2027-01-07"]
    assert rows[0]["years"] == 1 and rows[1]["birthday"]


def test_access_and_filters(app, client):
    for arg in ("page=0", "kind=x", "period=x"):
        assert client.get(LIST+"?"+arg).status_code == 400
    assert app.test_client().get(LIST).status_code == 401
    token = create_access_token(identity="2", additional_claims={"tenant_id": 1, "emp_type": "Engineering"})
    assert client.get(LIST, headers={"Authorization": "Bearer "+token}).status_code == 403
