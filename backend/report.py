"""A printable report for one session."""
from html import escape

from database import clock
from diagnostics import reference_text, show
from reference_ranges import NAMES, UNITS
from serial_parser import FIELDS

STYLE = """
@font-face{font-family:Geist;src:url(/vendor/geist.woff2) format('woff2');font-weight:100 900}
body{font:14px/1.5 Geist,system-ui,sans-serif;color:#171717;max-width:860px;margin:48px auto;padding:0 24px}
h1{font-size:26px;font-weight:600;letter-spacing:-.02em;margin:0 0 4px}h2{font-size:16px;font-weight:600;margin:36px 0 8px}
p{margin:0 0 8px;color:#525252}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th{font-weight:500;color:#666;text-align:left}th,td{padding:8px 12px 8px 0;border-bottom:1px solid #ebebeb;vertical-align:top}
.n{text-align:right}td:last-child,th:last-child{padding-left:12px}.sim{background:#fff4d6;color:#5c4100;padding:10px 14px;border-radius:8px;margin:16px 0}
button{font:inherit;font-weight:500;border:0;border-radius:8px;padding:7px 14px;background:#171717;color:#fff;float:right;cursor:pointer}
@media print{button{display:none}body{margin:0;max-width:none}}"""


def build_report(session, rows, events, config):
    simulated = session["source"] == "simulation"
    e = lambda x: escape(str(x))
    summary = []
    for f in FIELDS:
        values = [r[f] for r in rows if r[f] is not None]
        cells = [show(min(values)), show(sum(values) / len(values)), show(max(values))] if values else ["No data"] * 3
        summary.append(f"<tr><td>{e(NAMES[f])} ({e(UNITS[f])})</td>" + "".join(f"<td class=n>{c}</td>" for c in cells)
                       + f"<td class=n>{len(rows) - len(values)}</td>"
                       + f"<td>{e(reference_text(f, config) or 'Not set')}</td></tr>")
    found = {}
    for ev in reversed(events):
        if ev["possible_causes"]:
            item = found.setdefault((ev["parameter"], ev["note"]), {**ev, "times": 0, "worst": ev["status"]})
            item["times"] += 1
            if ev["status"] == "Critical":
                item["worst"] = "Critical"
    findings = "".join(
        f"<tr><td>{e(i['note'])}<br>{e(i['worst'])}, first at {clock(i['timestamp'], '%H:%M:%S')}, {i['times']} time{'s' if i['times'] > 1 else ''}</td>"
        f"<td>{e(i['possible_causes'])}</td><td>{e(i['recommendation'])}</td></tr>" for i in found.values())
    span = f"{clock(rows[0]['timestamp'])} to {clock(rows[-1]['timestamp'], '%H:%M:%S')}" if rows else clock(session["started"])
    return f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>Car health report {session['id']}</title><style>{STYLE}</style>
<button onclick="print()">Print or save PDF</button>
<h1>Car health report</h1><p>Session {session['id']}, {e(span)}, {len(rows)} readings</p>
{'<div class=sim>These readings were simulated. They did not come from a car.</div>' if simulated else ''}
<h2>Readings</h2><table><tr><th>Parameter<th class=n>Lowest<th class=n>Average<th class=n>Highest<th class=n>Missing or invalid<th>Reference now</tr>{''.join(summary)}</table>
<h2>Findings</h2>{f'<table><tr><th>Finding<th>Possible causes<th>Recommended checks</tr>{findings}</table>' if findings else '<p>No reading left its reference range. Parameters without a range were not judged.</p>'}
<h2>Limits of this report</h2><p>This is a monitoring prototype. A finding is an area to inspect, not a confirmed fault, and a report without findings does not mean the car is safe to drive. References are the ranges set when this report was opened.</p></html>"""
