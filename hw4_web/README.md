# ДЗ 4 - Температура в пяти городах Северо-Запада в Flask + Docker-шаблоне

**Автор:** Онуферко Яна, 466956

Одна страница с графиком и кнопками одного фильтра. Приложение использует готовый шаблон преподавателя (Flask + Docker, пример Citi Bike); мои изменения - свой CSV в `data/`, настройки в `config.py`, оформление осей и легенды в `myplot.py`, этот README.

![Скриншот работающей страницы](screenshot.png)

## 1. Данные

**Источник:** [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api) - открытое API без ключа. Лицензия CC BY 4.0: *Weather data by [Open-Meteo.com](https://open-meteo.com/)*.

**Как подготовлен CSV** (в корне репозитория, ДЗ 2-3, Flask этого не делает):
1. `src/collect.py` - сырой снимок `data/raw/openmeteo_5cities_2026-11-09_2026-11-15_collected_20261218T183843Z.csv` (840 строк: 5 городов × 7 дней × 24 часа);
2. `src/clean.py` - очистка, проверки `assert` и агрегация по суткам → `data/processed/openmeteo_daily_city.csv`;
3. этот файл скопирован без изменений в `hw4_web/data/openmeteo_daily_city.csv`.

Сырые данные вручную не редактировались.

**Файл:** `data/openmeteo_daily_city.csv`
- период: **09.11.2026-15.11.2026** (по местному времени каждого города);
- **35 строк** = 5 городов × 7 дней;
- **одна строка = одни сутки в одном городе.**

| Столбец | Смысл |
|---|---|
| `city` | Город: Riga, Tallinn, Helsinki, Saint Petersburg, Moscow |
| `date` | Дата, местное время города |
| `temp_mean_c` | Среднесуточная температура воздуха на 2 м, °C (среднее 24 почасовых значений) |
| `temp_min_c`, `temp_max_c` | Минимум и максимум за сутки, °C |
| `precipitation_sum_mm` | Сумма осадков за сутки, мм |
| `wind_mean_kmh` | Средняя скорость ветра на 10 м, км/ч |
| `hours_observed` | Число часов с данными (во всех строках 24) |

**Ограничения данных:**
- это реанализ (модельная реконструкция погоды) для ближайшего узла сетки модели, а не измерения метеостанций;
- среднесуточная температура = среднее 24 почасовых значений, это не официальная методика метеослужб;
- сутки считаются по местному времени: Москва и Санкт-Петербург в UTC+3, Рига, Таллин и Хельсинки в UTC+2;
- одна неделя ноября - вывод не переносится на сезон или год.

## 2. Настройки графика (`config.py`)

| Настройка | Значение | Почему |
|---|---|---|
| `X_COLUMN` | `date` | показываем динамику по дням |
| `Y_COLUMN` | `temp_mean_c` | исследовательский вопрос - про среднесуточную температуру |
| `FILTER_COLUMN` | `city` | пользователь сравнивает города |
| `CHART_TYPE` | `line` | X - последовательность дат |
| `AGGREGATION` | `mean` | на пару (город, дата) одна строка, значения не меняются; если бы строк было несколько, температуру нужно усреднять, а не суммировать |
| `X_IS_DATE` | `True` | `date` хранится как `2026-11-15` |

## 3. Фильтр

Один GET-параметр `filter`, столбец `city`:

| Значение `filter` | Кнопка |
|---|---|
| `all` (по умолчанию) | Все города - пять линий на одном графике (не сумма и не среднее) |
| `Riga` | Рига |
| `Tallinn` | Таллин |
| `Helsinki` | Хельсинки |
| `Saint Petersburg` | Санкт-Петербург (в адресе: `Saint+Petersburg`) |
| `Moscow` | Москва |

Любое другое значение - готовая ошибка 400.

## 4. Запуск без Docker

Из папки `hw4_web` (Python 3.12).

### Windows (PowerShell)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python check_setup.py
python app.py
```

### Git Bash / Linux / macOS

```bash
python -m venv .venv
source .venv/Scripts/activate   # Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
python check_setup.py
python app.py
```

Откройте http://127.0.0.1:5000. Остановка: `Ctrl+C`.

## 5. Запуск через Docker

Из папки `hw4_web`:

```bash
docker compose up --build
```

Откройте http://localhost:5000. Остановка: `Ctrl+C`, затем `docker compose down`.

CSV не копируется в образ (`data/` в `.dockerignore`) и подключается только для чтения через volume `./data:/app/data:ro`.

## 6. Проверочные URL

| URL | Ожидаемый результат |
|---|---|
| `/` | все 5 городов, активна кнопка «Все города» |
| `/?filter=Riga` | одна линия - Рига |
| `/?filter=Saint+Petersburg` | одна линия - Санкт-Петербург |
| `/chart.png?filter=Moscow` | PNG-график только для Москвы |
| `/?filter=Paris` | ошибка 400 «Неизвестное значение фильтра» |

Все адреса проверены локально (`python app.py`) и в Docker (`docker compose up --build`).

## 7. Использование стороннего кода

- `app.py`, `check_setup.py`, `templates/`, `static/`, `Dockerfile`, `compose.yaml` - готовый шаблон преподавателя, без изменений.
- `myplot.py` - шаблон преподавателя; добавлены две строки оформления (легенда справа, даты в формате `15.11`).
- Сбор и очистка данных - мои скрипты из ДЗ 2-3 (`src/collect.py`, `src/clean.py` в корне репозитория).