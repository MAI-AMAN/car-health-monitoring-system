# Car Health Monitoring System

A web dashboard for an ESP32 car-monitoring prototype. It reads the text the ESP32 already prints to the Serial Monitor. The firmware is not changed, and nothing is ever sent to the board.

## Start

Mac: double-click `start.command`. The first run downloads two Python packages, so it needs internet. After that it works offline.

Windows or Linux:

```
python -m venv .venv
.venv\Scripts\pip install -r backend\requirements.txt      (Linux: .venv/bin/pip install -r backend/requirements.txt)
.venv\Scripts\python backend\app.py                        (Linux: .venv/bin/python backend/app.py)
```

Then open http://localhost:5055.

1. **Close the Arduino Serial Monitor.** Only one program can read the port. The dashboard has its own serial view.
2. Click **Choose port** and pick the ESP32.
3. Open **Setup** and say what each sensor measures. Until a range is set, a reading is shown but not judged.
4. For vibration and gas, wait until readings are steady, then use **Record baseline now**.

No board nearby? **Try with simulated data** runs the whole dashboard. **Simulated faults**, in the connection menu, shows how it looks when things go wrong. Simulated sessions are labelled everywhere and use their own settings.

## If a reading is not recognised

Open the serial view (top right). Recognised values are named beside each line. If one is not, open Setup, then Serial labels, and copy the exact words printed before its value. To check a saved log: `.venv/bin/python backend/serial_parser.py log.txt`

## Files

| File | Job |
|---|---|
| `backend/serial_reader.py` | USB port, reconnecting, simulator |
| `backend/serial_parser.py` | Text to readings |
| `backend/reference_ranges.py` | Ranges, weights and settings |
| `backend/diagnostics.py` | Status, possible causes, health score |
| `backend/monitor.py` | Joins the parts into one live state |
| `backend/database.py`, `report.py`, `app.py` | Storage, printable report, web server |
| `frontend/` | The page. Chart.js, Geist and Phosphor icons are included in `vendor/` with their licences |

Tests: `.venv/bin/python -m unittest discover tests` (Mac or Linux)

More: [architecture](docs/system_architecture.md), [reference ranges](docs/sensor_reference_ranges.md), [testing](docs/testing_procedure.md)

## Limits

This is a monitoring prototype, not an OBD-II scanner. A finding is an area to inspect, not a confirmed fault, and a good score does not mean the car is safe to drive.
