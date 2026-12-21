import pytest

import app as m

FORM = {"name": "Asha", "email": "asha@example.com", "department": "IT",
        "position": "DevOps Engineer", "salary": "50000", "csrf": "t"}


def make_client(monkeypatch, role="admin"):
    calls = []

    def fake_query(sql, params=None, one=False):
        calls.append(sql)
        return None if one else []

    monkeypatch.setattr(m, "query", fake_query)
    monkeypatch.setattr(m, "load_user", lambda _: {"id": 1, "email": "a@b.c", "role": role, "employee_id": 5})
    client = m.app.test_client()
    with client.session_transaction() as s:
        s["uid"], s["csrf"] = 1, "t"
    return client, calls


def test_login_required():
    assert m.app.test_client().get("/").headers["Location"].endswith("/login")


def test_add_employee(monkeypatch):
    client, calls = make_client(monkeypatch)
    assert client.post("/add", data=FORM).status_code == 302
    assert "INSERT INTO employees" in calls[0]


def test_invalid_salary(monkeypatch):
    client, calls = make_client(monkeypatch)
    client.post("/add", data={**FORM, "salary": "abc"})
    assert calls == []


@pytest.mark.parametrize("path", ["/add", "/delete/1", "/leave/1/approved"])
def test_employee_role_blocked(monkeypatch, path):
    client, _ = make_client(monkeypatch, "employee")
    assert client.post(path, data=FORM).status_code == 403


def test_csrf_required(monkeypatch):
    client, _ = make_client(monkeypatch)
    assert client.post("/delete/1").status_code == 400


def test_delete_only_deactivates(monkeypatch):
    client, calls = make_client(monkeypatch)
    client.post("/delete/1", data={"csrf": "t"})
    assert calls[0].startswith("UPDATE employees SET status")


def test_health_db_down(monkeypatch):
    def boom():
        raise RuntimeError("down")
    monkeypatch.setattr(m, "get_connection", boom)
    assert m.app.test_client().get("/health").status_code == 503


def test_employee_cannot_reset_others(monkeypatch):
    client, _ = make_client(monkeypatch, "employee")
    assert client.post("/reset-password/1", data=FORM).status_code == 403
