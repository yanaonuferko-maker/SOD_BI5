"""Быстрая проверка CSV и config.py перед запуском Flask.

Запуск из корня проекта: python check_setup.py
Если настройки неверны, программа выведет причину до запуска сервера.
"""
import app
import config

print("Проверка пройдена: CSV и config.py совместимы.")
print(f"CSV: {app.csv_source()}")
print(f"Строк: {len(app.DATA)}")
print(f"Столбцы: {', '.join(app.DATA.columns)}")
print(f"Ось X: {config.X_COLUMN}")
print(f"Ось Y: {config.Y_COLUMN}")
print(f"Фильтр: {config.FILTER_COLUMN}")
print("\nКоличество строк по категориям:")
print(app.DATA[config.FILTER_COLUMN].value_counts().to_string())
print("\nТеперь можно запустить: python app.py")
