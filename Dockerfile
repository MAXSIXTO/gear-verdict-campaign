# Zero-dependency image for the Gear Verdict daily campaign web view.
# No pip install, no keys, no database. Python standard library only.
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUTF8=1 \
    PYTHONUNBUFFERED=1

COPY . .

EXPOSE 10000

CMD ["sh", "-c", "exec python3 server.py"]
