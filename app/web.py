import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from . import store
from .table_views import build_tables, table_parameters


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


def dashboard_context(db_path, query, index_path, start=None, end=None, *, error=None, entry=None, form=None, saved=None):
    data = store.report(db_path, start, end)
    params = table_parameters(query)
    today = date.today().isoformat()
    return {
        **data, "platforms": PLATFORMS, "expense_labels": EXPENSE_LABELS,
        "chart_max": max((row["revenue"] for row in data["by_platform"]), default=0) or 1,
        "expense_max": max((data["totals"][kind] for kind in store.EXPENSES), default=0) or 1,
        "tables": build_tables(data, params, index_path), "table_params": params,
        "max_operation_date": today,
        "default_operation_date": min(data["period"]["end"], today),
        "all_periods_url": f"{index_path}?{urlencode(params)}" if params else index_path,
        "error": error, "entry": entry, "form": form or {}, "saved": saved,
    }


def post_operation(db_path, kind, form):
    day = parse_day(form.get("day", ""))
    product_id = parse_quantity(form.get("product_id", ""))
    quantity = parse_quantity(form.get("quantity", ""))
    unit_amount = parse_amount(form.get("unit_amount", ""))
    platform = form.get("platform", "Ozon")
    expenses = (0, 0, 0)
    if kind == "sale":
        if platform not in PLATFORMS:
            raise ValueError("???????? ????????.")
        expenses = tuple(parse_amount(form.get(name, "") or "0") for name in store.EXPENSES)
    store.post_entry(db_path, kind, product_id, day, quantity, unit_amount, platform, expenses)
    return day


def operation_redirect(index_path, query, start, end, day, kind):
    params = {
        **table_parameters(query),
        "start": min(start or day, day), "end": max(end or day, day), "saved": kind,
    }
    return f"{index_path}?{urlencode(params)}"
