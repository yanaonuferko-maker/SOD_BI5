# Готовый образ Flask-приложения. CSV сюда намеренно не копируется.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install \
    --no-cache-dir \
    --trusted-host pypi.org \
    --trusted-host files.pythonhosted.org \
    --timeout 60 \
    --retries 5 \
    -r requirements.txt

COPY app.py config.py myplot.py check_setup.py ./
COPY templates/ ./templates/
COPY static/ ./static/

EXPOSE 5000
CMD ["python", "app.py"]
