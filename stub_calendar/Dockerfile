FROM python:3.12.7-slim-bookworm
ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install "fastapi>=0.115,<1.0" "uvicorn>=0.30,<1.0" \
    && groupadd --system stub && useradd --system --gid stub --no-create-home stub
COPY stub_calendar ./stub_calendar
USER stub
EXPOSE 9000
HEALTHCHECK --interval=5s --timeout=3s --retries=20 --start-period=5s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:9000/control/mode', timeout=2)"
CMD ["uvicorn", "stub_calendar.main:app", "--host", "0.0.0.0", "--port", "9000"]
