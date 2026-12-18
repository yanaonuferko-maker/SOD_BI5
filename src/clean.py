"""Очистка сырого снимка Open-Meteo: data/raw -> data/processed (ДЗ 3).

Запуск из корня проекта:
    python src/clean.py
    python src/clean.py --input data/raw/<конкретный_снимок>.csv

По умолчанию берется самый свежий файл data/raw/openmeteo_5cities_*.csv.
Сырой файл только читается: результат пишется в data/processed/ и при
повторном запуске перезаписывается целиком (дубликаты не накапливаются).

Выход:
    data/processed/openmeteo_hourly_clean.csv  - почасовые данные после очистки
    data/processed/openmeteo_daily_city.csv    - сутки x город: средняя, мин., макс. температура
    data/processed/cleaning_journal.csv        - журнал правил: строк до/после, что могли потерять
    data/processed/quality_report.json         - короткий отчет о качестве
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

RAW_DIR = Path("data/raw")
RAW_PATTERN = "openmeteo_5cities_*.csv"
DEFAULT_OUTPUT_DIR = Path("data/processed")

KEY = ["city", "time"]
MEASURES = ["temperature_2m", "precipitation", "wind_speed_10m"]
NUMERIC_COLUMNS = [
    "requested_latitude", "requested_longitude", "grid_latitude", "grid_longitude",
    "elevation_m", "utc_offset_seconds", *MEASURES,
]
EXPECTED_CITIES = {"Riga", "Tallinn", "Helsinki", "Saint Petersburg", "Moscow"}
EXPECTED_TIMEZONES = {"Europe/Riga", "Europe/Tallinn", "Europe/Helsinki", "Europe/Moscow"}

# Физически невозможные значения (граница с запасом шире мировых рекордов):
# такие значения - сбой, а не погода. Их заменяем на NaN, строку не удаляем.
IMPOSSIBLE = {
    "temperature_2m": (-60.0, 50.0),   # °C
    "precipitation": (0.0, 300.0),     # мм/ч
    "wind_speed_10m": (0.0, 250.0),    # км/ч
}
# Редкие, но возможные значения: только флаг, без удаления.
TEMP_JUMP_C = 6.0          # изменение температуры больше чем на 6 °C за час
STRONG_WIND_KMH = 62.0     # 62 км/ч = 8 баллов по Бофорту (шторм)
HEAVY_PRECIP_MM = 10.0     # больше 10 мм за час - очень сильный дождь/снег
MAX_GRID_SHIFT_DEG = 0.3   # узел сетки модели не дальше 0.3° от запрошенной точки
MIN_KEEP_SHARE = 0.95      # после очистки должно остаться >= 95% строк


def log_step(journal: list[dict], step: str, field: str, rule: str, reason: str,
             before: int, after: int, values_affected: int, could_lose: str) -> None:
    """Одна строка журнала очистки (поля - как в таблице из задания)."""
    journal.append({
        "step": step,
        "field": field,
        "rule": rule,
        "reason": reason,
        "rows_before": before,
        "rows_after": after,
        "rows_removed": before - after,
        "values_affected": values_affected,
        "could_lose": could_lose,
    })


def convert_types(df: pd.DataFrame, journal: list[dict]) -> pd.DataFrame:
    """Строки -> datetime / float / string. Ошибки разбора не скрываем, а останавливаемся."""
    out = df.copy()

    original = out["time"]
    parsed = pd.to_datetime(original, format="%Y-%m-%dT%H:%M", errors="coerce")
    bad = original.notna() & parsed.isna()
    if bad.any():
        raise ValueError(f"Не удалось разобрать time: {original[bad].head(3).tolist()}")
    out["time"] = parsed

    for column in NUMERIC_COLUMNS:
        original = out[column]
        parsed = pd.to_numeric(original, errors="coerce")
        bad = original.notna() & parsed.isna()
        if bad.any():
            raise ValueError(f"Не удалось разобрать {column}: {original[bad].head(3).tolist()}")
        out[column] = parsed
    out["utc_offset_seconds"] = out["utc_offset_seconds"].astype("int64")

    out["city"] = out["city"].astype("string").str.strip()
    out["timezone"] = out["timezone"].astype("string").str.strip()

    log_step(journal, "01_convert_types", "time; числовые поля; city, timezone",
             "time -> datetime (формат ISO), числа -> float, city/timezone -> string",
             "В CSV все читается строками; ошибочные значения не превращаются молча в NaN",
             len(df), len(out), 0, "Ничего: при ошибке разбора скрипт останавливается")
    return out


def drop_exact_duplicates(df: pd.DataFrame, journal: list[dict]) -> pd.DataFrame:
    """Удаляет только полные копии строк."""
    out = df.drop_duplicates().copy()
    log_step(journal, "02_drop_exact_duplicates", "все поля",
             "drop_duplicates() по всем столбцам",
             "Полная копия строки не несет новой информации (например, повтор при склейке)",
             len(df), len(out), 0, "Ничего: остается одна из одинаковых строк")
    return out


def check_key_conflicts(df: pd.DataFrame, journal: list[dict]) -> pd.DataFrame:
    """Повтор ключа (city, time) с разными значениями - не удаляем молча, а останавливаемся."""
    repeated = df.duplicated(subset=KEY, keep=False)
    if repeated.any():
        example = df.loc[repeated, KEY + MEASURES].head(6)
        raise ValueError(f"Конфликтующие версии ключа (city, time):\n{example}")
    log_step(journal, "03_check_key_conflicts", "city + time",
             "Проверка повторов ключа; при конфликте - остановка, а не drop_duplicates(subset=...)",
             "Нельзя угадать, какая из двух температур за один час верна",
             len(df), len(df), 0, "Ничего: строки не удаляются")
    return df


def mask_impossible_values(df: pd.DataFrame, journal: list[dict]) -> pd.DataFrame:
    """Физически невозможные значения -> NaN (строка остается, т.к. другие поля могут быть верны)."""
    out = df.copy()
    for column, (low, high) in IMPOSSIBLE.items():
        bad = out[column].notna() & ~out[column].between(low, high)
        out.loc[bad, column] = np.nan
        log_step(journal, f"04_mask_impossible_{column}", column,
                 f"Значение вне [{low}; {high}] -> NaN",
                 "Такое значение невозможно физически - это сбой данных, а не погода",
                 len(df), len(out), int(bad.sum()),
                 "Реальное экстремальное значение, если граница выбрана слишком узко (граница шире мировых рекордов)")
    return out


def add_time_features(df: pd.DataFrame, journal: list[dict]) -> pd.DataFrame:
    """Производные поля времени. time в данных - местное время города."""
    out = df.copy()
    out["date"] = out["time"].dt.strftime("%Y-%m-%d")
    out["hour"] = out["time"].dt.hour.astype("int64")
    out["time_utc"] = out["time"] - pd.to_timedelta(out["utc_offset_seconds"], unit="s")
    log_step(journal, "05_add_time_features", "date, hour, time_utc",
             "date и hour из местного time; time_utc = time - utc_offset_seconds",
             "Сутки сравниваем по местному времени каждого города; UTC нужен для синхронного сравнения",
             len(df), len(out), 0, "Ничего: исходный time сохранен")
    return out


def flag_rare_values(df: pd.DataFrame, journal: list[dict]) -> pd.DataFrame:
    """Редкие, но возможные значения помечаем флагами и не удаляем."""
    out = df.sort_values(KEY).copy()
    jump = out.groupby("city")["temperature_2m"].diff().abs()
    out["temp_jump_flag"] = jump > TEMP_JUMP_C
    out["strong_wind_flag"] = out["wind_speed_10m"] >= STRONG_WIND_KMH
    out["heavy_precip_flag"] = out["precipitation"] >= HEAVY_PRECIP_MM
    flagged = int(out[["temp_jump_flag", "strong_wind_flag", "heavy_precip_flag"]].any(axis=1).sum())
    log_step(journal, "06_flag_rare_values", "temperature_2m, wind_speed_10m, precipitation",
             f"Флаги: скачок > {TEMP_JUMP_C} °C/ч, ветер >= {STRONG_WIND_KMH} км/ч, осадки >= {HEAVY_PRECIP_MM} мм/ч",
             "Шторм или резкое похолодание бывают на самом деле; удалять их по IQR/3σ было бы искажением",
             len(df), len(out), flagged, "Ничего: строки и значения сохранены, добавлены флаги")
    return out.reset_index(drop=True)


def validate(df: pd.DataFrame, journal: list[dict], raw_rows: int) -> pd.DataFrame:
    """Инварианты, без которых результат нельзя отдавать в анализ (ДЗ 4)."""
    # 1. Ключ непустой и уникален.
    assert df[KEY].notna().all().all(), "Пустой city или time"
    assert not df.duplicated(subset=KEY).any(), "Ключ (city, time) не уникален"
    # 2. Только ожидаемые города и часовые пояса.
    assert set(df["city"]) == EXPECTED_CITIES, f"Набор городов не совпадает: {sorted(set(df['city']))}"
    assert set(df["timezone"]).issubset(EXPECTED_TIMEZONES), f"Неожиданный часовой пояс: {set(df['timezone'])}"
    # 3. Полнота: у каждого города каждые сутки ровно 24 часа 0..23.
    hours = df.groupby(["city", "date"])["hour"].agg(["count", "nunique", "min", "max"])
    assert (hours["count"] == 24).all() and (hours["nunique"] == 24).all(), (
        f"Не во всех сутках 24 часа:\n{hours[hours['count'] != 24]}"
    )
    assert (hours["min"] == 0).all() and (hours["max"] == 23).all(), "Часы не покрывают 0..23"
    # 4. Критическое поле для вопроса - температура - без пропусков и в допустимом диапазоне.
    assert df["temperature_2m"].notna().all(), "Есть пропуски температуры: среднесуточную считать нельзя"
    low, high = IMPOSSIBLE["temperature_2m"]
    assert df["temperature_2m"].between(low, high).all(), "Температура вне допустимого диапазона"
    # 5. Осадки и ветер не отрицательные (там, где значения есть).
    assert (df["precipitation"].dropna() >= 0).all(), "Отрицательные осадки"
    assert (df["wind_speed_10m"].dropna() >= 0).all(), "Отрицательная скорость ветра"
    # 6. Узел сетки модели близко к запрошенной точке города.
    shift = np.maximum(
        (df["grid_latitude"] - df["requested_latitude"]).abs(),
        (df["grid_longitude"] - df["requested_longitude"]).abs(),
    )
    assert (shift <= MAX_GRID_SHIFT_DEG).all(), "Узел сетки слишком далеко от города"
    # 7. Очистка не выбросила заметную часть данных.
    assert len(df) >= MIN_KEEP_SHARE * raw_rows, f"Осталось меньше {MIN_KEEP_SHARE:.0%} строк"

    log_step(journal, "07_validate", "все",
             "assert: ключ, города, 24 часа в сутках, температура, знаки, сетка, доля строк",
             "Без этих условий сравнение среднесуточной температуры городов некорректно",
             len(df), len(df), 0, "Ничего: при нарушении скрипт останавливается")
    return df


def clean_dataframe(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Весь конвейер через pipe. Возвращает очищенные данные и журнал."""
    journal: list[dict] = []
    clean = (
        raw.copy()
        .pipe(convert_types, journal)
        .pipe(drop_exact_duplicates, journal)
        .pipe(check_key_conflicts, journal)
        .pipe(mask_impossible_values, journal)
        .pipe(add_time_features, journal)
        .pipe(flag_rare_values, journal)
        .pipe(validate, journal, raw_rows=len(raw))
    )
    return clean, pd.DataFrame(journal)


def build_daily(clean: pd.DataFrame) -> pd.DataFrame:
    """Сутки x город. Среднесуточная температура = среднее 24 почасовых значений."""
    daily = (
        clean.groupby(["city", "date"], as_index=False)
        .agg(
            temp_mean_c=("temperature_2m", "mean"),
            temp_min_c=("temperature_2m", "min"),
            temp_max_c=("temperature_2m", "max"),
            precipitation_sum_mm=("precipitation", "sum"),
            wind_mean_kmh=("wind_speed_10m", "mean"),
            hours_observed=("temperature_2m", "count"),
        )
    )
    numeric = ["temp_mean_c", "temp_min_c", "temp_max_c", "precipitation_sum_mm", "wind_mean_kmh"]
    daily[numeric] = daily[numeric].round(2)
    return daily.sort_values(["date", "city"]).reset_index(drop=True)


def build_quality_report(input_path: Path, raw: pd.DataFrame, clean: pd.DataFrame) -> dict:
    """Короткий отчет: его можно сравнить после повторного запуска."""
    return {
        "input_file": input_path.name,
        "input_rows": int(len(raw)),
        "output_rows": int(len(clean)),
        "exact_duplicates_in_raw": int(raw.duplicated().sum()),
        "key_unique": bool(not clean.duplicated(subset=KEY).any()),
        "cities": sorted(clean["city"].unique().tolist()),
        "dates": [clean["date"].min(), clean["date"].max()],
        "missing_values": {c: int(clean[c].isna().sum()) for c in MEASURES},
        "temp_jump_flags": int(clean["temp_jump_flag"].sum()),
        "strong_wind_flags": int(clean["strong_wind_flag"].sum()),
        "heavy_precip_flags": int(clean["heavy_precip_flag"].sum()),
        "temperature_range_c": [float(clean["temperature_2m"].min()), float(clean["temperature_2m"].max())],
        "checks_passed": [
            "key_city_time_not_null_and_unique",
            "expected_cities_and_timezones",
            "24_hours_per_city_day",
            "temperature_complete_and_in_range",
            "precipitation_and_wind_nonnegative",
            "grid_point_within_0.3_deg",
            "at_least_95_percent_rows_kept",
        ],
    }


def find_latest_raw() -> Path:
    files = sorted(RAW_DIR.glob(RAW_PATTERN))
    if not files:
        raise FileNotFoundError(f"В {RAW_DIR} нет файлов {RAW_PATTERN}. Сначала: python src/collect.py")
    return files[-1]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Очистка снимка Open-Meteo")
    parser.add_argument("--input", type=Path, default=None, help="сырой CSV (по умолчанию - самый свежий)")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    input_path = args.input or find_latest_raw()
    if not input_path.exists():
        raise FileNotFoundError(f"Нет входного файла: {input_path}")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    print(f"Вход: {input_path}")

    # dtype=str: читаем все строками, типы приводим явно в convert_types.
    raw = pd.read_csv(input_path, dtype=str, encoding="utf-8")
    clean, journal = clean_dataframe(raw)
    daily = build_daily(clean)

    out = args.output_dir
    clean.to_csv(out / "openmeteo_hourly_clean.csv", index=False, encoding="utf-8")
    daily.to_csv(out / "openmeteo_daily_city.csv", index=False, encoding="utf-8")
    journal.to_csv(out / "cleaning_journal.csv", index=False, encoding="utf-8")
    report = build_quality_report(input_path, raw, clean)
    (out / "quality_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    with pd.option_context("display.width", 200, "display.max_colwidth", 40):
        print(journal[["step", "rows_before", "rows_after", "values_affected"]].to_string(index=False))
    print("\nВсе проверки (assert) пройдены.")
    print(f"Строк: {len(raw)} -> {len(clean)}")
    print(f"Результаты: {out}/")


if __name__ == "__main__":
    main()