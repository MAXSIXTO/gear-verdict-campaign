# Gear Verdict daily campaign

Zero-dependency Gear Verdict campaign generator and web view.
Python 3.12 standard library only. No pip packages, no keys, no database.

## What is here

| Path | What it is |
|---|---|
| `scan.py` | Fetches live Amazon Best Sellers pages, scores products, writes `picks/` |
| `generate.py` | Builds the day's X post, Pinterest pin and short-video script in `queue/` |
| `commission_rates.json` | Editable Associates rates, keyword overrides, brands, penalties and weights |
| `items.json` | The five existing Gear Verdict guide pages |
| `server.py` | Small HTTP server for Render |
| `queue/` | Generated daily queue files |
| `test_offline.py` and `tests/` | Offline check. No secrets, no network |

## Run the server

```sh
python3 server.py
```

The server reads `PORT` (default `10000`) and binds to `0.0.0.0`.

Endpoints:

- `GET /ok` - health check
- `GET /` - HTML page with the latest queue markdown
- `GET /latest.md` and `GET /latest.json` - latest queue files
- `GET /dates` - list of available queue dates
- `GET /queue/YYYY-MM-DD.md` or `.json` - one day's queue
- `GET /status` - last `/run` result
- `GET` or `POST /run` - scan live Amazon demand and build today's queue (`?date=YYYY-MM-DD` is optional)

If Amazon blocks the scan, `/run` returns HTTP 500 with a clear error. The page
shows a red error banner and keeps serving the last good queue.

## Run the generator by hand

```sh
python3 scan.py --date 2026-12-24
python3 generate.py --date 2026-12-24
python3 test_offline.py
```

## Render

Use Docker runtime with the root `Dockerfile` and health check path `/ok`.
No environment variables are required. The service reads `PORT` from Render.
