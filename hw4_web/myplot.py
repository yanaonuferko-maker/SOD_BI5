"""Построение графика Matplotlib по выбранному срезу.

Менять этот файл не обязательно: тип графика и подписи задаются в config.py.
Здесь можно при желании изменить цвета, размер и оформление.
"""
from io import BytesIO

import matplotlib

# Backend без графического окна: одинаково работает локально и на сервере.
matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

import config


def make_chart(data: pd.DataFrame, selected: str) -> BytesIO:
    """Возвращает PNG в памяти, не сохраняя временные файлы на диск."""
    # DATA не изменяется: для каждого запроса создаётся отдельный срез.
    if selected == "all":
        view = data
        series_keys = [key for key in config.FILTER_OPTIONS if key != "all"]
    else:
        view = data[data[config.FILTER_COLUMN] == selected]
        series_keys = [selected]

    if view.empty:
        raise ValueError("Для выбранного фильтра нет строк")

    # Если один X встречается внутри категории несколько раз, применяем
    # выбранную в config.py агрегацию: mean/sum/min/max/median.
    aggregated = (
        view.groupby(
            [config.X_COLUMN, config.FILTER_COLUMN],
            as_index=False,
            sort=True,
        )[config.Y_COLUMN]
        .agg(config.AGGREGATION)
    )

    fig, ax = plt.subplots(figsize=(10, 5), dpi=140)

    if config.CHART_TYPE == "line":
        for key in series_keys:
            group = aggregated[aggregated[config.FILTER_COLUMN] == key]
            if not group.empty:
                ax.plot(
                    group[config.X_COLUMN],
                    group[config.Y_COLUMN],
                    marker="o",
                    linewidth=2,
                    label=config.FILTER_OPTIONS[key],
                )
        if selected == "all":
            # Легенда справа от графика, чтобы не закрывать линии.
            ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.01, 1))
        if config.X_IS_DATE:
            # Даты в формате 15.11 вместо 2026-11-15.
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))

    else:  # CHART_TYPE == "bar"
        plot_data = aggregated.copy()
        # Даты удобнее показать как обычные текстовые категории.
        if config.X_IS_DATE:
            plot_data[config.X_COLUMN] = plot_data[config.X_COLUMN].dt.strftime("%Y-%m-%d")
        # Числовую ось (например, часы) не переводим в текст: иначе pivot
        # отсортирует её как 0, 1, 10, 11..., а не как 0, 1, 2...23.

        if selected == "all":
            # Каждая категория фильтра получает собственную группу столбцов.
            pivot = plot_data.pivot(
                index=config.X_COLUMN,
                columns=config.FILTER_COLUMN,
                values=config.Y_COLUMN,
            )
            pivot = pivot.reindex(columns=series_keys)
            pivot = pivot.rename(columns=config.FILTER_OPTIONS)
            pivot.plot(kind="bar", ax=ax, width=0.8)
            ax.legend(frameon=False)
        else:
            ax.bar(
                plot_data[config.X_COLUMN],
                plot_data[config.Y_COLUMN],
                color="#247ba0",
            )

    selected_label = config.FILTER_OPTIONS[selected]
    ax.set_title(f"{config.Y_LABEL}: {selected_label}", loc="left", fontweight="bold")
    ax.set_xlabel(config.X_LABEL)
    ax.set_ylabel(config.Y_LABEL)
    ax.grid(axis="y", color="#d6d6d6", alpha=0.8)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="x", rotation=30)
    fig.tight_layout()

    output = BytesIO()
    fig.savefig(output, format="png", bbox_inches="tight")
    plt.close(fig)  # Figure не накапливается в памяти при новых запросах.
    output.seek(0)
    return output