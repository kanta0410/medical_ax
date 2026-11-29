"""ローカル画面。外部へは送らない。"""

from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from nurse_shift.domain import Problem
from nurse_shift.service import Service, ServiceError

BAD_INPUT = (KeyError, TypeError, ValueError)
ADMIN_TOKEN_ENV = "NURSE_SHIFT_ADMIN_TOKEN"
# .env.example に書いた置き文字。このままでは通さない。
_PLACEHOLDER_ADMIN_TOKEN = "replace-with-a-long-random-token"

ROOT = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))


def create_app(db_path: str | None = None, problem: Problem | None = None) -> FastAPI:
    path = db_path or os.environ.get("NURSE_SHIFT_DB") or str(ROOT.parent / "data" / "demo.sqlite")
    service = Service(path, problem)
    service.init()
    app = FastAPI(title="西3病棟 欠員復旧")
    app.state.service = service
    app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/state")
    def state() -> dict:
        return service.snapshot()

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, error: str = ""):
        return TEMPLATES.TemplateResponse(
            request,
            "index.html",
            {"snap": service.snapshot(), "error": error},
        )

    @app.post("/api/reset")
    async def reset(request: Request):
        body, as_json = await _read(request)
        denied = _guard_admin(request, body, as_json)
        if denied is not None:
            return denied
        service.reset()
        return _done(as_json, service)

    @app.post("/api/vacancies")
    async def open_vacancy(request: Request):
        body, as_json = await _read(request)
        try:
            staff_id, day = str(body["staff_id"]), int(body["day"])
        except BAD_INPUT:
            return _fail(as_json, ServiceError("スタッフと対象日を指定してください"))
        try:
            vacancy_id = service.open_vacancy(staff_id, day)
        except ServiceError as exc:
            return _fail(as_json, exc)
        if as_json:
            payload = service.snapshot()
            payload["vacancy_id"] = vacancy_id
            return JSONResponse(payload)
        return RedirectResponse(f"/#vacancy-{vacancy_id}", status_code=303)

    @app.post("/api/vacancies/{vacancy_id}/ask")
    async def ask(vacancy_id: int, request: Request):
        body, as_json = await _read(request)
        if not body.get("staff_id"):
            return _fail(as_json, ServiceError("打診する候補を指定してください"), vacancy_id)
        try:
            service.ask(vacancy_id, str(body["staff_id"]))
        except ServiceError as exc:
            return _fail(as_json, exc, vacancy_id)
        return _done(as_json, service, vacancy_id)

    @app.post("/api/vacancies/{vacancy_id}/respond")
    async def respond(vacancy_id: int, request: Request):
        body, as_json = await _read(request)
        if not body.get("staff_id") or not body.get("decision"):
            return _fail(as_json, ServiceError("応答する候補と応答内容を指定してください"), vacancy_id)
        try:
            service.respond(vacancy_id, str(body["staff_id"]), str(body["decision"]))
        except ServiceError as exc:
            return _fail(as_json, exc, vacancy_id)
        return _done(as_json, service, vacancy_id)

    @app.post("/api/vacancies/{vacancy_id}/admin")
    async def admin(vacancy_id: int, request: Request):
        body, as_json = await _read(request)
        denied = _guard_admin(request, body, as_json, vacancy_id)
        if denied is not None:
            return denied
        try:
            service.confirm_admin(vacancy_id)
        except ServiceError as exc:
            return _fail(as_json, exc, vacancy_id)
        return _done(as_json, service, vacancy_id)

    @app.post("/api/vacancies/{vacancy_id}/apply")
    async def apply(vacancy_id: int, request: Request):
        body, as_json = await _read(request)
        try:
            result = service.mock_apply(
                vacancy_id,
                str(body.get("name") or "桐谷 透"),
                _flag(body.get("night_ok", "1")),
                _flag(body.get("leader", "1")),
            )
        except ServiceError as exc:
            return _fail(as_json, exc, vacancy_id)
        if as_json:
            payload = service.snapshot()
            payload["apply"] = result
            return JSONResponse(payload)
        anchor = f"/#vacancy-{vacancy_id}"
        if not result["accepted"]:
            anchor = f"/?error={quote(result['reason'])}#vacancy-{vacancy_id}"
        return RedirectResponse(anchor, status_code=303)

    return app


async def _read(request: Request) -> tuple[dict, bool]:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            data = await request.json()
        except ValueError:
            data = None
        return (data if isinstance(data, dict) else {}), True
    form = await request.form()
    return {key: form.get(key) for key in form.keys()}, False


def _configured_admin_token() -> str:
    token = os.environ.get(ADMIN_TOKEN_ENV, "").strip()
    if not token or token == _PLACEHOLDER_ADMIN_TOKEN:
        return ""
    return token


def _presented_token(request: Request, body: dict) -> str:
    header = request.headers.get("x-admin-token", "").strip()
    if header:
        return header
    raw = body.get("admin_token", "")
    if raw is None:
        return ""
    return str(raw).strip()


def _token_matches(provided: str, expected: str) -> bool:
    # 長さの違いで早く返さない。クエリ文字列は見ない。
    return hmac.compare_digest(
        hashlib.sha256(provided.encode("utf-8")).digest(),
        hashlib.sha256(expected.encode("utf-8")).digest(),
    )


def _guard_admin(request: Request, body: dict, as_json: bool, vacancy_id: int | None = None):
    expected = _configured_admin_token()
    if not expected:
        return _deny(as_json, "管理者トークンが未設定です", 503, vacancy_id)
    if not _token_matches(_presented_token(request, body), expected):
        return _deny(as_json, "管理者の確認に失敗しました", 401, vacancy_id)
    return None


def _flag(value) -> bool:
    return str(value).lower() in {"1", "true", "yes", "on"}


def _done(as_json: bool, service: Service, vacancy_id: int | None = None):
    if as_json:
        return JSONResponse(service.snapshot())
    anchor = "/" if vacancy_id is None else f"/#vacancy-{vacancy_id}"
    return RedirectResponse(anchor, status_code=303)


def _fail(as_json: bool, exc: ServiceError, vacancy_id: int | None = None):
    return _deny(as_json, exc.message, exc.status, vacancy_id)


def _deny(as_json: bool, message: str, status: int, vacancy_id: int | None = None):
    if as_json:
        return JSONResponse({"error": message}, status_code=status)
    target = f"/?error={quote(message)}"
    if vacancy_id is not None:
        target += f"#vacancy-{vacancy_id}"
    return RedirectResponse(target, status_code=303)
