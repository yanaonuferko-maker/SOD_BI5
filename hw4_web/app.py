"""Готовое Flask-приложение для ДЗ 4.

Студент обычно редактирует только config.py и добавляет свой CSV в data/.
Этот файл отвечает за чтение CSV, проверку настроек и HTTP-маршруты.

использование кода должно быть осмысленным.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
from flask import Flask, abort, render_template, request, send_file, url_for

import config
from myplot import make_chart

BASE_DIR = Path(__file__).resolve().parent


def csv_source():
    """Возвращает путь к локальному CSV или готовый HTTP(S)-адрес."""
    source = str(config.CSV_PATH)
    if source.startswith(("http://", "https://")):
        return source
    path = Path(source).expanduser()
    return path if path.is_absolute() else BASE_DIR / path


def validate_settings() -> None:
    """Останавливает запуск с понятным сообщением об ошибке в config.py."""
    if config.CHART_TYPE not in {"line", "bar"}:
        raise ValueError('CHART_TYPE должен быть "line" или "bar"')
    if config.AGGREGATION not in {"mean", "sum", "min", "max", "median"}:
        raise ValueError('AGGREGATION: "mean", "sum", "min", "max" или "median"')
    if not config.FILTER_OPTIONS:
        raise ValueError("FILTER_OPTIONS не должен быть пустым")
    if config.DEFAULT_FILTER not in config.FILTER_OPTIONS:
        raise ValueError("DEFAULT_FILTER отсутствует среди ключей FILTER_OPTIONS")
    if len({config.X_COLUMN, config.Y_COLUMN, config.FILTER_COLUMN}) != 3:
        raise ValueError("X_COLUMN, Y_COLUMN и FILTER_COLUMN должны быть тремя разными столбцами")


def load_data():
    """Читает готовый CSV один раз и проверяет только необходимые поля."""
    validate_settings()
    source = csv_source()
    if not str(source).startswith(("http://", "https://")) and not source.exists():
        raise FileNotFoundError(
            f"CSV не найден: {source}. Положите файл в data/ и проверьте CSV_PATH в config.py"
        )

    frame = pd.read_csv(source)
    required = [config.X_COLUMN, config.Y_COLUMN, config.FILTER_COLUMN]
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError(
            f"В CSV нет столбцов: {', '.join(missing)}. "
            f"Доступные столбцы: {', '.join(frame.columns)}"
        )
    if frame.empty:
        raise ValueError("CSV не содержит строк")

    # Это не очистка исходного файла: типы проверяются только в памяти.
    frame = frame.copy()
    frame[config.FILTER_COLUMN] = frame[config.FILTER_COLUMN].astype("string").str.strip()

    missing_values = frame[required].isna().sum()
    missing_values = missing_values[missing_values > 0]
    if not missing_values.empty:
        details = ", ".join(f"{key}: {value}" for key, value in missing_values.items())
        raise ValueError(f"В необходимых столбцах есть пропуски ({details}). Подготовьте CSV заранее")

    if config.X_IS_DATE:
        frame[config.X_COLUMN] = pd.to_datetime(frame[config.X_COLUMN], errors="raise")
    frame[config.Y_COLUMN] = pd.to_numeric(frame[config.Y_COLUMN], errors="raise")

    # Все реальные категории должны быть явно перечислены в настройках.
    allowed = set(config.FILTER_OPTIONS).difference({"all"})
    actual = set(frame[config.FILTER_COLUMN].unique())
    unknown = sorted(actual.difference(allowed))
    if unknown:
        raise ValueError(
            f"В FILTER_COLUMN есть категории, которых нет в FILTER_OPTIONS: {', '.join(unknown)}"
        )
    if "all" in actual:
        raise ValueError('Значение "all" зарезервировано шаблоном. Переименуйте категорию в CSV')
    return frame


# CSV читается один раз при старте, а не при каждом HTTP-запросе.
DATA = load_data()
app = Flask(__name__)


def selected_filter() -> str:
    """Читает и проверяет единственный GET-параметр filter."""
    value = request.args.get("filter", config.DEFAULT_FILTER)
    if value not in config.FILTER_OPTIONS:
        abort(400, description="Неизвестное значение фильтра. Используйте одну из кнопок на странице.")
    return value


@app.get("/")
def index():
    """Возвращает HTML-страницу; график браузер запросит отдельно."""
    selected = selected_filter()
    return render_template(
        "index.html",
        page_title=config.PAGE_TITLE,
        page_subtitle=config.PAGE_SUBTITLE,
        filter_label=config.FILTER_LABEL,
        filter_options=config.FILTER_OPTIONS,
        selected=selected,
        selected_label=config.FILTER_OPTIONS[selected],
        chart_url=url_for("chart_png", filter=selected),
        source_note=config.SOURCE_NOTE,
    )


@app.get("/chart.png")
def chart_png():
    """Строит PNG по тому же значению фильтра и возвращает его в браузер."""
    selected = selected_filter()
    image = make_chart(DATA, selected)
    return send_file(image, mimetype="image/png", max_age=0)


@app.errorhandler(400)
@app.errorhandler(404)
def show_error(error):
    return render_template(
        "error.html",
        status=error.code,
        message=getattr(error, "description", "Страница не найдена"),
    ), error.code


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False,
    )
