"""Обмен таблицами Excel. Файлы отчётов формируются в памяти по запросу."""

from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from xml.etree.ElementTree import ParseError
from openpyxl.utils.exceptions import InvalidFileException

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
LABELS = {
    "date": "Дата", "sku": "Товар", "store_id": "Магазин", "sales": "Продажи",
    "price": "Цена", "snap": "SNAP", "event": "Событие", "prediction": "План продаж, ед.",
    "scenario_id": "Код варианта", "scenario_name": "Вариант", "currency": "Валюта",
    "profit": "Расчётный результат", "revenue": "Выручка", "cogs": "Себестоимость проданного",
    "sales_units": "Продано, ед.", "lost_sales_units": "Не хватило, ед.",
    "demand_units": "Ожидаемый спрос, ед.", "ending_stock_units": "Конечный запас, ед.",
    "pipeline_units": "В пути, ед.", "service_level": "Доля обеспеченного спроса",
    "procurement_spend": "Стоимость размещённых заказов", "holding_cost": "Хранение",
    "ordering_cost": "Оформление заказов", "promo_cost": "Затраты на промо",
    "opening_stock": "Запас на начало", "received": "Получено", "demand": "Спрос",
    "lost_sales": "Не хватило", "ordered": "Заказано", "closing_stock": "Запас на конец",
    "pipeline": "В пути", "model": "Метод", "MAE": "Средняя ошибка, ед.",
    "RMSE": "Крупные ошибки, ед.", "WAPE_percent": "Ошибка прогноза, %",
    "bias_units": "Смещение, ед.", "window": "Проверочный период",
    "initial_stock_units": "Начальный запас, ед.", "ordered_units": "Заказано, ед.",
    "received_units": "Получено, ед.", "order_count": "Число заказов",
    "orders_count": "Число заказов", "total_demand": "Ожидаемый спрос, ед.",
    "initial_stock_value": "Стоимость начального запаса", "ending_stock_value": "Стоимость конечного запаса",
    "pipeline_value": "Стоимость товара в пути", "cost_of_goods_sold": "Себестоимость проданного",
    "stock_balance": "Проверка баланса товара",
    "horizon_days": "Горизонт, дней", "sku_count": "Число товаров",
    "name": "Название", "products": "Число товаров", "stockout_days": "Товаро-дней с нехваткой",
}
ALIASES = {**{key: key for key in LABELS}, **{label.casefold(): key for key, label in LABELS.items()}}
MODEL_LABELS = {"linear_ridge": "По истории и календарю", "seasonal_naive": "Как на прошлой неделе", "mean7": "Средний уровень"}


def read_table(source):
    """Первый лист: заголовки в первой строке, затем не более 50 000 записей."""
    raw = source.read() if hasattr(source, "read") else Path(source).read_bytes()
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 80 * 1024 * 1024:
                raise ValueError("Книга Excel слишком велика после распаковки.")
        book = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            sheet = book.worksheets[0]
            if (sheet.max_column or 0) > 40:
                raise ValueError("В таблице допускается не более 40 столбцов.")
            rows = sheet.iter_rows(max_col=41)
            header = next(rows, ())
            columns = [str(cell.value).strip() if cell.value is not None else "" for cell in header]
            while columns and not columns[-1]:
                columns.pop()
            if len(columns) > 40:
                raise ValueError("В таблице допускается не более 40 столбцов.")
            if not columns:
                raise ValueError("На первом листе нет заголовков таблицы.")
            names = [ALIASES.get(name.casefold(), name) for name in columns]
            if len(set(names)) != len(names) or "" in names:
                raise ValueError("У столбцов должны быть разные непустые названия.")
            values = []
            for index, row in enumerate(rows, 2):
                if index > 50001:
                    raise ValueError("В таблице допускается не более 50 000 строк.")
                if any(cell.data_type == "f" for cell in row):
                    raise ValueError("В исходных данных нужны значения, а не формулы Excel.")
                value = [cell.value for cell in row[:len(names)]]
                if all(item is None for item in value):
                    continue
                values.append(value)
                if len(values) > 50000:
                    raise ValueError("В таблице допускается не более 50 000 строк.")
            return pd.DataFrame(values, columns=names)
        finally:
            book.close()
    except (BadZipFile, KeyError, IndexError, OSError, ParseError, InvalidFileException) as error:
        raise ValueError("Не удалось прочитать книгу. Выберите исправный файл Excel .xlsx.") from error


def excel_bytes(rows, title, columns=None, notes=()):
    """Создаёт читаемую книгу с числовыми ячейками, фильтром и закреплённой шапкой."""
    book = Workbook()
    sheet = book.active
    sheet.title = title
    keys = columns or list(rows[0] if rows else [])
    sheet.append([LABELS.get(key, key) for key in keys])
    for row in rows:
        values = []
        for key in keys:
            value = row.get(key)
            if isinstance(value, str) and key == "date":
                value = datetime.strptime(value[:10], "%Y-%m-%d")
            elif key == "model":
                value = MODEL_LABELS.get(value, value)
            elif key == "sku" and value == "ALL":
                value = "Все товары"
            values.append(value)
        sheet.append(values)
        # Текст сохраняется текстом, в том числе названия, начинающиеся со знака =.
        for cell, value in zip(sheet[sheet.max_row], values):
            if isinstance(value, str):
                cell.data_type = "s"
            cell.number_format = "yyyy-mm-dd" if isinstance(value, (datetime, date)) else (
                "0.0%" if keys[cell.column-1] == "service_level" else "#,##0.00" if isinstance(value, float) else "General")
    for cell in sheet[1]:
        cell.font = Font(name="Calibri", bold=True, color="000000")
        cell.fill = PatternFill("solid", fgColor="EDEFF4")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    sheet.row_dimensions[1].height = 36
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for index, key in enumerate(keys, 1):
        sheet.column_dimensions[get_column_letter(index)].width = 29 if key in {"scenario_name", "model"} else 21
    if notes:
        explanation = book.create_sheet("Пояснения")
        for note in notes:
            explanation.append([note])
        explanation.column_dimensions["A"].width = 105
        for row in explanation:
            row[0].alignment = Alignment(wrap_text=True, vertical="center")
            explanation.row_dimensions[row[0].row].height = 42
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def sales_template():
    return excel_bytes([], "Продажи", ["date", "sku", "sales", "price", "store_id", "snap", "event"], [
        "На первом листе заполните ежедневные продажи: Дата, Товар, Продажи, Цена. Не оставляйте демонстрационные строки.",
        "Одна строка — один товар за один день. Для каждого товара нужен одинаковый полный дневной период.",
        "Дата — ячейка даты Excel или ГГГГ-ММ-ДД. Товар — текстовый код. Продажи — целое число от нуля, цена — положительное число.",
        "Магазин необязателен; одна книга относится к одному магазину. SNAP и Событие — 0 или 1. Пустые необязательные столбцы можно удалить.",
        "Если календарные признаки не указаны, события не учитываются. Нужны значения, а не формулы Excel.",
        "Максимум 50 000 строк и 20 товаров. Минимум 63 дня; для плана на 28 дней — минимум 84 дня истории.",
    ])
