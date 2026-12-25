# System architecture

```text
Sensors -> ESP32 (unchanged) -> USB serial, 115200 baud
  -> serial_reader.py   reads lines, reconnects
  -> serial_parser.py   finds labels, builds frames
  -> monitor.py         live state, checked 4 times a second
       -> diagnostics.py + reference_ranges.py   status and causes
       -> database.py                            SQLite
  -> app.py             JSON on localhost only
  -> browser            asks for the state once a second
```

**Why a Python bridge and not Web Serial:** recording continues when the page is closed, any browser works, and history is kept in SQLite.

**Frames.** One loop of the firmware is one row. Fields arrive in a fixed order, so a field that goes backwards in that order starts a new frame. A known field absent from a finished frame is marked missing.

**Data honesty.** A value is stored exactly as received. The only conversions are printed units (mV to V, mA to A, mm or m to cm). `nan`, "No echo", 0 cm and impossible values are stored as empty, with the original text in the `invalid` column.

**Database.** `sensor_readings` and `diagnostic_history` follow the project brief, plus `session_id`. `diagnostic_history` gets a row when a status changes, not for every reading. Timestamps are Unix seconds.

**Long charts** show the true lowest and highest reading of each time slice, so short spikes stay visible.
