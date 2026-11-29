"""POST /api/reset と /api/vacancies/{id}/admin はサーバー側のトークンがいる。"""

from pathlib import Path

from fastapi.testclient import TestClient

from nurse_shift.domain import Problem, Staff
from nurse_shift.main import create_app

TOKEN = "test-admin-token"


def _problem() -> Problem:
    return Problem(
        facility="架空病棟",
        start_date="2026-11-16",
        staff=(
            Staff("a", "架空A", leader=True, night_ok=True),
            Staff("b", "架空B", leader=True, night_ok=False),
            Staff("c", "架空C", leader=False, night_ok=False),
        ),
        days=1,
        demand={"D": 1, "E": 0, "N": 1},
        preferences=frozenset(),
    )


def _client(tmp_path: Path) -> TestClient:
    app = create_app(str(tmp_path / "auth.sqlite"), _problem())
    return TestClient(app)


def _night_holder(client: TestClient) -> tuple[str, int]:
    state = client.get("/api/state").json()
    for person in state["staff"]:
        for cell in person["cells"]:
            if cell["shift"] == "N":
                return person["id"], cell["day"]
    raise AssertionError("no night shift")


def test_page_does_not_embed_admin_token(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NURSE_SHIFT_ADMIN_TOKEN", TOKEN)
    client = _client(tmp_path)
    page = client.get("/")
    assert page.status_code == 200
    assert TOKEN not in page.text
    assert 'name="admin_token"' in page.text
    assert "トークンはページに書き込みません" in page.text or "管理者トークン" in page.text


def test_reset_and_admin_fail_closed_without_configured_token(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NURSE_SHIFT_ADMIN_TOKEN", raising=False)
    client = _client(tmp_path)
    staff_id, day = _night_holder(client)
    opened = client.post("/api/vacancies", json={"staff_id": staff_id, "day": day})
    assert opened.status_code == 200
    vacancy_id = opened.json()["vacancy_id"]

    blocked = client.post("/api/reset", json={}, headers={"X-Admin-Token": TOKEN})
    assert blocked.status_code == 503
    assert blocked.json()["error"] == "管理者トークンが未設定です"
    assert TOKEN not in blocked.text
    assert client.get("/api/state").json()["vacancies"][0]["id"] == vacancy_id

    admin = client.post(f"/api/vacancies/{vacancy_id}/admin", json={"admin_token": TOKEN})
    assert admin.status_code == 503
    assert client.get("/api/state").json()["vacancies"][0]["posting"] is None

    monkeypatch.setenv("NURSE_SHIFT_ADMIN_TOKEN", "   ")
    blank = client.post("/api/reset", json={}, headers={"X-Admin-Token": TOKEN})
    assert blank.status_code == 503
    assert blank.json()["error"] == "管理者トークンが未設定です"
    assert client.get("/api/state").json()["vacancies"][0]["id"] == vacancy_id

    monkeypatch.setenv("NURSE_SHIFT_ADMIN_TOKEN", "replace-with-a-long-random-token")
    placeholder = client.post(
        "/api/reset",
        json={},
        headers={"X-Admin-Token": "replace-with-a-long-random-token"},
    )
    assert placeholder.status_code == 503
    assert client.get("/api/state").json()["vacancies"][0]["id"] == vacancy_id


def test_wrong_token_does_not_reset_or_confirm_and_query_string_is_ignored(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NURSE_SHIFT_ADMIN_TOKEN", TOKEN)
    client = _client(tmp_path)
    staff_id, day = _night_holder(client)
    opened = client.post("/api/vacancies", json={"staff_id": staff_id, "day": day})
    vacancy_id = opened.json()["vacancy_id"]

    wrong = client.post("/api/reset", json={"admin_token": "wrong-" + TOKEN})
    assert wrong.status_code == 401
    assert wrong.json()["error"] == "管理者の確認に失敗しました"
    assert TOKEN not in wrong.text
    assert "wrong-" not in wrong.text

    via_query = client.post(f"/api/reset?admin_token={TOKEN}", json={})
    assert via_query.status_code == 401
    assert client.get("/api/state").json()["vacancies"][0]["id"] == vacancy_id

    form = client.post(
        f"/api/vacancies/{vacancy_id}/admin",
        data={"admin_token": "nope"},
        follow_redirects=False,
    )
    assert form.status_code == 303
    assert "error=" in form.headers["location"]
    assert TOKEN not in form.headers["location"]
    assert client.get("/api/state").json()["vacancies"][0]["posting"] is None


def test_header_resets_and_form_token_opens_admin_posting(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NURSE_SHIFT_ADMIN_TOKEN", TOKEN)
    client = _client(tmp_path)
    staff_id, day = _night_holder(client)
    opened = client.post("/api/vacancies", json={"staff_id": staff_id, "day": day})
    assert opened.status_code == 200
    vacancy_id = opened.json()["vacancy_id"]
    assert opened.json()["vacancies"][0]["can_admin"] is True

    admin = client.post(
        f"/api/vacancies/{vacancy_id}/admin",
        data={"admin_token": TOKEN},
        follow_redirects=False,
    )
    assert admin.status_code == 303
    posting = client.get("/api/state").json()["vacancies"][0]["posting"]
    assert posting["status"] == "open"

    reset = client.post("/api/reset", json={}, headers={"X-Admin-Token": TOKEN})
    assert reset.status_code == 200
    assert reset.json()["vacancies"] == []
    assert TOKEN not in reset.text


def test_ordinary_routes_stay_open_without_admin_token(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NURSE_SHIFT_ADMIN_TOKEN", raising=False)
    client = _client(tmp_path)
    assert client.get("/api/health").json() == {"ok": True}
    staff_id, day = _night_holder(client)
    opened = client.post("/api/vacancies", json={"staff_id": staff_id, "day": day})
    assert opened.status_code == 200
    assert opened.json()["vacancy_id"]
