from urllib.parse import urlencode


SALES_COLUMNS = (
    ("product", "Товар"), ("sold_at", "Дата"), ("quantity", "Кол-во"),
    ("revenue", "Выручка"), ("cogs", "FIFO"), ("profit", "Прибыль"),
)
RECEIPT_COLUMNS = (
    ("product", "Товар"), ("id", "Партия"), ("received_at", "Дата"),
    ("quantity", "Кол-во"), ("unit_cost", "Цена закупки"), ("amount", "Сумма"),
)
STOCK_COLUMNS = (
    ("product", "Товар"), ("sku", "SKU"), ("quantity", "Кол-во"), ("cost", "Стоимость по FIFO"),
)
FINANCE_COLUMNS = (
    ("revenue", "Выручка"), ("cogs", "FIFO"), ("commission", "Комиссия"),
    ("logistics", "Логистика"), ("advertising", "Реклама"), ("expenses", "Расходы"),
    ("profit", "Прибыль"), ("margin", "Маржа"),
)
TABLES = {
    "products": ("by_product", (("name", "Товар"), *FINANCE_COLUMNS), "name", "name"),
    "platform-finance": ("by_platform", (("name", "Площадка"), *FINANCE_COLUMNS), "name", None),
    "sales": ("sales", SALES_COLUMNS, "-sold_at", "product"),
    "receipts": ("receipts", RECEIPT_COLUMNS, "-received_at", "product"),
    "stock": ("stock", STOCK_COLUMNS, "product", "product"),
}


def table_parameters(query):
    params = {}
    for section, (_, columns, _, name_key) in TABLES.items():
        search_key = f"{section}_q"
        search = query.get(search_key, "").strip()[:100]
        if name_key and search:
            params[search_key] = search
        sort_key = f"{section}_sort"
        sorting = query.get(sort_key, "")
        if sorting.removeprefix("-") in {key for key, _ in columns}:
            params[sort_key] = sorting
    return params


def sort_value(row, key):
    value = row["quantity"] * row["unit_cost"] if key == "amount" else row[key]
    return value.casefold() if isinstance(value, str) else value


def build_tables(data, params, index_path):
    tables = {}
    period = data["period"]
    for section, (source, columns, default_sort, name_key) in TABLES.items():
        search_key = f"{section}_q"
        search = params.get(search_key, "")
        sort_key = f"{section}_sort"
        sorting = params.get(sort_key, default_sort)
        key = sorting.removeprefix("-")
        descending = sorting.startswith("-")
        rows = data[source]
        if search:
            needle = search.casefold()
            rows = [row for row in rows if needle in row[name_key].casefold()]
        defined = [row for row in rows if sort_value(row, key) is not None]
        ordered = sorted(defined, key=lambda row: sort_value(row, key), reverse=descending)
        ordered.extend(row for row in rows if sort_value(row, key) is None)
        headers = {}
        for column, label in columns:
            active = column == key
            next_sort = f"-{column}" if active and not descending else column
            query = urlencode({**period, **params, sort_key: next_sort})
            headers[column] = {
                "label": label,
                "direction": ("descending" if descending else "ascending") if active else None,
                "url": f"{index_path}?{query}#{section}",
            }
        reset_params = {name: value for name, value in params.items() if name != search_key}
        tables[section] = {
            "rows": ordered,
            "headers": headers,
            "search": search,
            "reset_url": f"{index_path}?{urlencode({**period, **reset_params})}#{section}",
        }
    return tables
