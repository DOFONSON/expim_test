import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import store
from .web import dashboard_context, day_label, money, operation_redirect, parse_period, percent, post_operation


ROOT = Path(__file__).parent


class EntryForm(BaseModel):
    product_id: str = ""
    day: str = ""
    quantity: str = ""
    unit_amount: str = ""
    platform: str = "Ozon"
    commission: str = ""
    logistics: str = ""
    advertising: str = ""
    start: str = ""
    end: str = ""


def create_app(database_path=None):
    db_path = Path(database_path or os.environ.get("EXPIM_DB") or ROOT.parent / "data" / "expim.sqlite3")

    @asynccontextmanager
    async def lifespan(_app):
        store.initialize(db_path)
        yield

    app = FastAPI(title="EXPIM", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    templates = Jinja2Templates(directory=ROOT / "templates")
    templates.env.filters.update(money=money, percent=percent, day_label=day_label)

    def dashboard(request, start=None, end=None, *, status_code=200, error=None, entry=None, form=None, saved=None):
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context=dashboard_context(
                db_path, request.query_params, request.url_for("index").path,
                start, end, error=error, entry=entry, form=form, saved=saved,
            ),
            status_code=status_code,
        )

    @app.get("/")
    def index(request: Request, start: str = "", end: str = "", saved: str = ""):
        try:
            start_day, end_day = parse_period(start, end)
        except ValueError as exc:
            return dashboard(request, error=str(exc), status_code=400)
        return dashboard(request, start_day, end_day, saved=saved)

    @app.post("/entries/{kind}")
    def add_entry(request: Request, kind: str, form: Annotated[EntryForm, Form()]):
        if kind not in {"receipt", "sale"}:
            return dashboard(request, error="Неизвестный тип операции.", status_code=404)
        start = end = None
        try:
            start, end = parse_period(form.start, form.end)
            day = post_operation(db_path, kind, form.model_dump())
        except ValueError as exc:
            return dashboard(
                request, start, end, error=str(exc), status_code=422, entry=kind, form=form.model_dump()
            )
        return RedirectResponse(
            operation_redirect(request.url_for("index").path, request.query_params, start, end, day, kind),
            status_code=303,
        )

    return app


app = create_app()
