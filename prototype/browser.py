from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app import store
from app.web import dashboard_context, day_label, money, operation_redirect, parse_period, percent, post_operation


DATABASE = Path("/expim-demo/expim.sqlite3")
TEMPLATES = Environment(loader=FileSystemLoader("app/templates"), autoescape=select_autoescape(("html",)))
TEMPLATES.filters.update(money=money, percent=percent, day_label=day_label)


class PageURL(str):
    def include_query_params(self, **params):
        url = urlsplit(self)
        query = urlencode({**dict(parse_qsl(url.query)), **params})
        return PageURL(urlunsplit(url._replace(query=query)))


def initialize():
    store.initialize(DATABASE)


def render(index_path, query_string):
    query = dict(parse_qsl(query_string))

    def url_for(name, **values):
        if name == "static":
            return PageURL(f"../app/static/{values['path']}")
        return PageURL(index_path)

    try:
        start, end = parse_period(query.get("start"), query.get("end"))
        context = dashboard_context(DATABASE, query, index_path, start, end, saved=query.get("saved"))
    except ValueError as exc:
        context = dashboard_context(DATABASE, query, index_path, error=str(exc))
    return TEMPLATES.get_template("dashboard.html").render(**context, url_for=url_for)


def submit(index_path, query_string, kind, form_string):
    form = dict(parse_qsl(form_string))
    query = dict(parse_qsl(query_string))
    try:
        if kind not in {"receipt", "sale"}:
            raise ValueError("Неизвестный тип операции.")
        start, end = parse_period(form.get("start"), form.get("end"))
        day = post_operation(DATABASE, kind, form)
    except ValueError as exc:
        return "error", str(exc)
    return "redirect", operation_redirect(index_path, query, start, end, day, kind)
