FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TASK_DATABASE=/data/tasks.sqlite3 \
    TASK_TIMEZONE=Africa/Lagos

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system taskapp && useradd --system --gid taskapp taskapp \
    && install -d -o taskapp -g taskapp /data
COPY app.py model.py planning.py evaluate.py ./
COPY data/ data/
COPY templates/ templates/
COPY static/ static/

USER taskapp
EXPOSE 8000
CMD ["gunicorn", "--preload", "--workers", "2", "--bind", "0.0.0.0:8000", "app:create_app()"]
