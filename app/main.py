import os
import re
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import store
from .table_views import build_tables, table_parameters


ROOT = Path(__file__).parent
PLATFORMS = ("Ozon", "Wildberries")
EXPENSE_LABELS = {"commission": "Комиссия", "logistics": "Логистика", "advertising": "Реклама"}


def money(kopecks):
    rubles = Decimal(kopecks) / 100
    amount = f"{rubles:,.2f}" if kopecks % 100 else f"{rubles:,.0f}"
    return amount.replace(",", "\u202f").replace(".", ",") + "\u00a0₽"


def percent(value):
    return "—" if value is None else f"{value:.2f}".replace(".", ",") + "\u00a0%"


def day_label(value):
    return date.fromisoformat(value).strftime("%d.%m.%Y")


def parse_day(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Укажите дату в календаре.")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError("Укажите действительную дату.") from exc


def parse_period(start, end):
    start = parse_day(start) if start else None
    end = parse_day(end) if end else None
    if start and end and start > end:
        raise ValueError("Начало периода должно быть раньше окончания или совпадать с ним.")
    return start, end


def parse_quantity(value):
    if not re.fullmatch(r"[0-9]{1,7}", value) or not 1 <= int(value) <= 1_000_000:
        raise ValueError("Введите целое количество от 1 до 1 000 000.")
    return int(value)


def parse_amount(value):
    value = value.strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", value):
        raise ValueError("Укажите неотрицательную сумму с точностью до двух знаков после запятой.")
    return int(Decimal(value) * 100)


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
        data = store.report(db_path, start, end)
        params = table_parameters(request.query_params)
        index_path = request.url_for("index").path
        today = date.today().isoformat()
        data["chart_max"] = max((row["revenue"] for row in data["by_platform"]), default=0) or 1
        data["expense_max"] = max((data["totals"][kind] for kind in store.EXPENSES), default=0) or 1
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={
                **data, "platforms": PLATFORMS, "expense_labels": EXPENSE_LABELS,
                "tables": build_tables(data, params, index_path), "table_params": params,
                "max_operation_date": today,
                "default_operation_date": min(data["period"]["end"], today),
                "all_periods_url": f"{index_path}?{urlencode(params)}" if params else index_path,
                "error": error, "entry": entry, "form": form or {}, "saved": saved,
            },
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
            day = parse_day(form.day)
            product_id = parse_quantity(form.product_id)
            quantity = parse_quantity(form.quantity)
            unit_amount = parse_amount(form.unit_amount)
            expenses = (0, 0, 0)
            if kind == "sale":
                if form.platform not in PLATFORMS:
                    raise ValueError("Выберите площадку.")
                expenses = tuple(parse_amount(getattr(form, name) or "0") for name in store.EXPENSES)
            store.post_entry(db_path, kind, product_id, day, quantity, unit_amount, form.platform, expenses)
        except ValueError as exc:
            return dashboard(
                request, start, end, error=str(exc), status_code=422, entry=kind, form=form.model_dump()
            )
        query = urlencode({
            **table_parameters(request.query_params),
            "start": min(start or day, day), "end": max(end or day, day), "saved": kind,
        })
        return RedirectResponse(f"{request.url_for('index').path}?{query}", status_code=303)

    return app


app = create_app()
