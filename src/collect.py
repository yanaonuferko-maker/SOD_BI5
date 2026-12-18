"""Сборщик сырого снимка Open-Meteo Historical Weather API (ДЗ 2).

Запуск из корня проекта:
    python src/collect.py
    python src/collect.py --start-date 2026-11-15 --end-date 2026-11-15   # только один день

Что делает:
    1. По очереди запрашивает почасовую погоду для 5 городов (с паузой между запросами).
    2. Склеивает ответы в одну таблицу: одна строка = один час в одном городе.
    3. Сохраняет новый сырой снимок в data/raw/ (имя файла содержит время сбора)
       и рядом JSON с метаданными: параметры запроса, время сбора, число строк.

Сырой снимок после сохранения вручную не редактируется.

Источник: Weather data by Open-Meteo.com, лицензия CC BY 4.0.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

API_URL = "https://archive-api.open-meteo.com/v1/archive"
HOURLY_FIELDS = ["temperature_2m", "precipitation", "wind_speed_10m"]

# Города и координаты 
CITIES = [
    {"city": "Riga", "latitude": 56.95, "longitude": 24.11, "timezone": "Europe/Riga"},
    {"city": "Tallinn", "latitude": 59.44, "longitude": 24.75, "timezone": "Europe/Tallinn"},
    {"city": "Helsinki", "latitude": 60.17, "longitude": 24.94, "timezone": "Europe/Helsinki"},
    {"city": "Saint Petersburg", "latitude": 59.94, "longitude": 30.31, "timezone": "Europe/Moscow"},
    {"city": "Moscow", "latitude": 55.75, "longitude": 37.62, "timezone": "Europe/Moscow"},
]

DEFAULT_START = "2026-11-09"  # неделя, которая заканчивается днем вопроса
DEFAULT_END = "2026-11-15"    # день исследовательского вопроса
RAW_DIR = Path("data/raw")

TIMEOUT_SEC = 20       # timeout для каждого запроса
PAUSE_SEC = 1.5        # пауза между запросами к API
MAX_ATTEMPTS = 3       # сколько раз пробуем запрос при 429 / 5xx / обрыве сети
MAX_DAYS = 31          # ограничение объема: не больше месяца за один запуск
HEADERS = {"User-Agent": "student-bi-course/1.0 (educational project, SOD_BI5)"}

RETRY_STATUS = {429, 500, 502, 503, 504}


def get_json(url: str, params: dict) -> dict:
    """Делает GET-запрос и возвращает JSON.

    - timeout на каждый запрос;
    - raise_for_status(): ошибка при кодах 4xx/5xx;
    - при 429 и 5xx или сетевом сбое - до MAX_ATTEMPTS попыток с растущей паузой;
    - при 400/404 (ошибка в параметрах) повтор бессмыслен - ошибка сразу.
    """
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT_SEC)
            if response.status_code in RETRY_STATUS and attempt < MAX_ATTEMPTS:
                wait = PAUSE_SEC * 2 ** attempt
                print(f"  код {response.status_code}, повтор через {wait:.0f} с (попытка {attempt})")
                time.sleep(wait)
                continue
            if response.status_code == 400:
                # Open-Meteo в теле ответа объясняет, какой параметр неверный.
                try:
                    reason = response.json().get("reason", response.text[:200])
                except ValueError:
                    reason = response.text[:200]
                raise requests.HTTPError(f"400 Bad Request: {reason}", response=response)
            response.raise_for_status()
            return response.json()
        except (requests.ConnectionError, requests.Timeout) as error:
            last_error = error
            if attempt < MAX_ATTEMPTS:
                wait = PAUSE_SEC * 2 ** attempt
                print(f"  сетевая ошибка: {error.__class__.__name__}, повтор через {wait:.0f} с")
                time.sleep(wait)
    raise RuntimeError(f"Запрос не удался после {MAX_ATTEMPTS} попыток: {last_error}")


def build_params(city: dict, start_date: str, end_date: str) -> dict:
    """Параметры запроса для одного города (словарем, а не ручной строкой)."""
    return {
        "latitude": city["latitude"],
        "longitude": city["longitude"],
        "start_date": start_date,
        "end_date": end_date,
        "hourly": ",".join(HOURLY_FIELDS),
        "timezone": city["timezone"],
    }


def response_to_frame(data: dict, city: dict) -> pd.DataFrame:
    """Блок hourly ('поле -> список значений') -> DataFrame + метаданные точки.

    Значения не меняются: это сырой снимок. Город и запрошенные координаты
    добавляются из параметров запроса, координаты узла сетки - из ответа API.
    """
    if "hourly" not in data:
        raise ValueError(f"{city['city']}: в ответе нет блока hourly, ключи: {list(data)}")
    frame = pd.DataFrame(data["hourly"])
    missing = [f for f in ["time", *HOURLY_FIELDS] if f not in frame.columns]
    if missing:
        raise ValueError(f"{city['city']}: в ответе нет полей {missing}")

    frame.insert(0, "city", city["city"])
    frame.insert(1, "requested_latitude", city["latitude"])
    frame.insert(2, "requested_longitude", city["longitude"])
    frame.insert(3, "grid_latitude", data.get("latitude"))
    frame.insert(4, "grid_longitude", data.get("longitude"))
    frame.insert(5, "elevation_m", data.get("elevation"))
    frame.insert(6, "timezone", data.get("timezone"))
    frame.insert(7, "utc_offset_seconds", data.get("utc_offset_seconds"))
    return frame


def collect_cities(cities: list[dict], start_date: str, end_date: str) -> tuple[pd.DataFrame, list[dict]]:
    """Цикл по городам с паузой между запросами. Возвращает таблицу и журнал запросов."""
    frames: list[pd.DataFrame] = []
    request_log: list[dict] = []

    for i, city in enumerate(cities):
        params = build_params(city, start_date, end_date)
        print(f"[{i + 1}/{len(cities)}] {city['city']} ...")
        try:
            data = get_json(API_URL, params)
            frame = response_to_frame(data, city)
            frames.append(frame)
            request_log.append({"city": city["city"], "params": params, "status": "ok", "rows": len(frame)})
            print(f"  ok, строк: {len(frame)}")
        except (requests.RequestException, RuntimeError, ValueError) as error:
            # Ошибку фиксируем по каждому городу, а не только печатаем.
            request_log.append({"city": city["city"], "params": params, "status": "error", "error": str(error)})
            print(f"  ОШИБКА: {error}")
        if i < len(cities) - 1:
            time.sleep(PAUSE_SEC)

    snapshot = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return snapshot, request_log


def save_raw(
    snapshot: pd.DataFrame, meta: dict, start_date: str, end_date: str, collected_at: datetime
) -> tuple[Path, Path]:
    """Сохраняет новый снимок: имя содержит период и время сбора, поэтому
    повторный запуск не перезаписывает старые файлы."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    stamp = collected_at.strftime("%Y%m%dT%H%M%SZ")
    base = f"openmeteo_5cities_{start_date}_{end_date}_collected_{stamp}"
    csv_path = RAW_DIR / f"{base}.csv"
    meta_path = RAW_DIR / f"{base}.meta.json"

    snapshot.to_csv(csv_path, index=False, encoding="utf-8")
    meta["csv_file"] = csv_path.name
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return csv_path, meta_path


def check_dates(start_date: str, end_date: str) -> None:
    """Проверяет формат и ограничивает объем сбора."""
    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")
    if end < start:
        raise SystemExit("end-date раньше start-date")
    if (end - start).days + 1 > MAX_DAYS:
        raise SystemExit(f"Слишком большой период: больше {MAX_DAYS} дней за один запуск")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8") 

    parser = argparse.ArgumentParser(description="Сбор сырого снимка Open-Meteo для 5 городов")
    parser.add_argument("--start-date", default=DEFAULT_START, help="первый день, YYYY-MM-DD")
    parser.add_argument("--end-date", default=DEFAULT_END, help="последний день, YYYY-MM-DD")
    args = parser.parse_args()
    check_dates(args.start_date, args.end_date)

    collected_at = datetime.now(timezone.utc).replace(microsecond=0)
    snapshot, request_log = collect_cities(CITIES, args.start_date, args.end_date)

    errors = [r for r in request_log if r["status"] != "ok"]
    if errors:
        # Неполный снимок не сохраняем: сравнивать 4 города из 5 нельзя.
        print(f"\nСнимок не сохранен: ошибок {len(errors)}. Запустите сборщик еще раз позже.")
        sys.exit(1)

    meta = {
        "source": "Open-Meteo Historical Weather API",
        "endpoint": API_URL,
        "license": "CC BY 4.0, Weather data by Open-Meteo.com",
        "collected_at_utc": collected_at.isoformat(),
        "start_date": args.start_date,
        "end_date": args.end_date,
        "hourly_fields": HOURLY_FIELDS,
        "units": {"temperature_2m": "°C", "precipitation": "mm", "wind_speed_10m": "km/h"},
        "rows": int(len(snapshot)),
        "cities": int(snapshot["city"].nunique()),
        "requests": request_log,
    }
    csv_path, meta_path = save_raw(snapshot, meta, args.start_date, args.end_date, collected_at)

    print(f"\nГотово. Строк: {len(snapshot)}, городов: {snapshot['city'].nunique()}")
    print(f"Снимок:     {csv_path}")
    print(f"Метаданные: {meta_path}")


if __name__ == "__main__":
    main()