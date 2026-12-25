"""Compare readings with the reference ranges and explain the result.

Wording rule: a reading points to an area to inspect. It never says a part failed.
"""
from reference_ranges import (BY_BASELINE, GROUPS, LIMIT_KEYS, NAMES, UNITS,
                              active_limits, is_set)

NORMAL, WARNING, CRITICAL, NO_DATA, INFO = (
    "Normal", "Warning", "Critical", "Insufficient Data", "Informational")
POINTS = {NORMAL: 100, WARNING: 50, CRITICAL: 0}

ELECTRICAL_LIMIT = "Check the voltage sensor's divider and scaling before suspecting the car."

RULES = {
    ("voltage", "low", "off"): {
        "title": "Voltage is low with the engine off",
        "causes": ["Battery not fully charged", "Ageing battery", "Loose or corroded terminals"],
        "checks": ["Measure the battery with a multimeter after it has rested",
                   "Clean and tighten the terminals", "Recharge the battery, then test it again"],
        "limit": ELECTRICAL_LIMIT},
    ("voltage", "high", "off"): {
        "title": "Voltage is high for a resting battery",
        "causes": ["Battery was charged or driven recently", "Engine state is set wrongly",
                   "Voltage sensor calibration"],
        "checks": ["Check the engine switch above matches the car", "Let the battery rest, then measure again"],
        "limit": ELECTRICAL_LIMIT},
    ("voltage", "low", "running"): {
        "title": "Voltage is low with the engine running",
        "causes": ["Alternator or charging circuit", "Loose or worn drive belt", "Poor cable or ground connection"],
        "checks": ["Measure across the battery with the engine running",
                   "Inspect the drive belt and alternator wiring", "Check the ground strap and terminals"],
        "limit": "Smart charging systems can lower the voltage on purpose. Check the car's specification."},
    ("voltage", "high", "running"): {
        "title": "Voltage is high with the engine running",
        "causes": ["Voltage regulator", "Charging control"],
        "checks": ["Confirm with a multimeter", "Have the charging system inspected if it stays high"],
        "limit": ELECTRICAL_LIMIT},
    ("voltage", "low", "rail"): {
        "title": "Supply voltage is low",
        "causes": ["Overloaded or failing supply", "Loose connection", "Voltage sensor scaling"],
        "checks": ["Measure the same point with a multimeter", "Check the supply's rating against its load"],
        "limit": "Judged only against the range you set for this supply."},
    ("voltage", "high", "rail"): {
        "title": "Supply voltage is high",
        "causes": ["Regulator or supply setting", "Voltage sensor scaling"],
        "checks": ["Measure the same point with a multimeter", "Disconnect sensitive modules if it is confirmed"],
        "limit": "Judged only against the range you set for this supply."},
    ("current", "high", "off"): {
        "title": "Current is flowing with the engine off",
        "causes": ["Parasitic draw", "Relay stuck on", "Wiring or an electrical module that stays awake"],
        "checks": ["Switch off lights and accessories, then measure again",
                   "Remove one fuse at a time to find the circuit"],
        "limit": "Only covers the circuit that passes through the current sensor."},
    ("current", "high", "running"): {
        "title": "Current is higher than expected",
        "causes": ["Excess electrical load", "Short circuit or damaged wiring", "Damaged component on this circuit"],
        "checks": ["Switch off loads on this circuit one by one", "Inspect the wiring and fuse",
                   "Stop using the circuit if wires feel hot"],
        "limit": "Only covers the circuit that passes through the current sensor."},
    ("current", "low", None): {
        "title": "Current is lower than expected",
        "causes": ["Load is switched off", "Poor connection or blown fuse", "Current sensor direction or zero offset"],
        "checks": ["Confirm the load is on", "Check the fuse and connections"],
        "limit": "Only covers the circuit that passes through the current sensor."},
    ("temperature", "high", "coolant"): {
        "title": "Coolant temperature is high",
        "causes": ["Low coolant level", "Radiator or fan", "Thermostat", "Water pump"],
        "checks": ["Stop safely and let the engine cool before opening anything",
                   "Check the coolant level when cold", "Check the fan and look for leaks"],
        "limit": "A DHT11 cannot measure coolant. This needs a rated coolant sensor."},
    ("temperature", "high", None): {
        "title": "Temperature is high at the sensor",
        "causes": ["Heat source close to the sensor", "Direct sunlight or a closed cabin", "Sensor placement"],
        "checks": ["Move the sensor away from heat and measure again", "Compare with another thermometer"],
        "limit": "This is the air around the sensor, not the engine."},
    ("temperature", "low", None): {
        "title": "Temperature is low at the sensor",
        "causes": ["Cold surroundings", "Sensor placement"],
        "checks": ["Compare with another thermometer"],
        "limit": "This is the temperature at the sensor only."},
    ("vibration", "high", None): {
        "title": "Vibration is above its baseline",
        "causes": ["Engine or transmission mounts", "Wheels and tyres", "Suspension", "Loose bracket or fitting"],
        "checks": ["Check that the sensor itself is mounted firmly", "Repeat at the same engine speed as the baseline",
                   "Inspect mounts, wheel balance and loose fittings"],
        "limit": "Vibration alone cannot show which part is responsible."},
    ("gas_adc", "high", None): {
        "title": "Gas sensor response is above its baseline",
        "causes": ["Fuel vapour or combustible gas near the sensor", "Smoke nearby", "Sensor still warming up or contaminated"],
        "checks": ["If you smell fuel, stop the engine, move away and avoid any flame",
                   "Inspect the fuel lines for leaks", "Let the sensor warm up, then record the baseline again"],
        "limit": "A raw MQ-2 value is not a gas concentration or an emissions test."},
    ("humidity", None, None): {
        "title": "Humidity is outside its range",
        "causes": ["Weather or cabin moisture", "Water near the sensor"],
        "checks": ["Check for damp around the sensor and wiring"],
        "limit": "Humidity does not show engine or vehicle health."},
}


def rule_for(field, side, config):
    battery = config["sources"]["voltage"] == "battery12"
    context = {"voltage": config["engine"] if battery else "rail", "current": config["engine"],
               "temperature": config["sources"]["temperature"]}.get(field)
    for key in ((field, side, context), (field, side, None), (field, None, None)):
        if key in RULES:
            return RULES[key]
    return {"title": f"{NAMES[field]} is outside its range", "causes": ["Sensor placement or wiring"],
            "checks": ["Repeat the measurement"], "limit": "One reading is not a diagnosis."}


def show(value):
    """12.0 -> "12", 0.763 -> "0.76"."""
    return f"{round(value, 2):g}"


def reference_text(field, config):
    unit = UNITS[field]
    if field.endswith("distance"):
        return f"Over {show(config['obstacle_cm'])} {unit}"
    lim = active_limits(config, field)
    if not is_set(lim):
        return None
    low = lim["low_warning"] if lim["low_warning"] is not None else lim["low_critical"]
    high = lim["high_warning"] if lim["high_warning"] is not None else lim["high_critical"]
    if low is not None and high is not None:
        return f"{show(low)} to {show(high)} {unit}"
    return f"Up to {show(high)} {unit}" if low is None else f"From {show(low)} {unit}"


def compare(value, lim):
    """Return (status, side) for a value. Limits themselves count as normal."""
    if lim["low_critical"] is not None and value < lim["low_critical"]:
        return CRITICAL, "low"
    if lim["high_critical"] is not None and value > lim["high_critical"]:
        return CRITICAL, "high"
    if lim["low_warning"] is not None and value < lim["low_warning"]:
        return WARNING, "low"
    if lim["high_warning"] is not None and value > lim["high_warning"]:
        return WARNING, "high"
    return NORMAL, None


def evaluate(field, latest, config, now, over_since=None):
    """Judge one parameter.

    latest: {"value", "raw", "reason", "time", "missing"} or None if never received.
    over_since: when voltage first rose above its critical limit.
    """
    out = {"field": field, "status": NO_DATA, "note": None, "reference": reference_text(field, config),
           "side": None, "finding": None}
    if latest is None:
        out["note"] = "Not received"
        return out
    if now - latest["time"] > config["stale_after"]:
        out["note"] = "Stale"
        return out
    if latest["missing"]:
        out["note"] = "Missing from the last update"
        return out
    if latest["value"] is None:
        out["note"] = "No echo" if latest["reason"] == "no echo" or field.endswith("distance") else "Invalid reading"
        return out

    value = latest["value"]
    if field.endswith("distance"):
        near = value <= config["obstacle_cm"]
        out["status"] = WARNING if near else NORMAL
        out["note"] = "Obstacle" if near else "Clear"
        return out

    lim = active_limits(config, field)
    if not is_set(lim):
        if field == "humidity":
            out["status"], out["note"] = INFO, "Informational"
        else:
            out["note"] = "Needs a range"
        return out

    status, side = compare(value, lim)
    if field == "voltage" and status == CRITICAL and side == "high" and \
            (over_since is None or now - over_since < config["voltage_sustain"]):
        status = WARNING          # a short spike is not yet a sustained fault
    out.update(status=status, side=side)
    if status in (WARNING, CRITICAL):
        out["finding"] = rule_for(field, side, config)
        base = config["baselines"].get(field) if field in BY_BASELINE else None
        if base:
            out["change"] = round((value - base) / base * 100)
    return out


def health(results, config):
    """Weighted score. Unavailable parameters are left out and lower the coverage."""
    parts, scored, total, possible = [], 0.0, 0.0, 0.0
    for key, group in GROUPS.items():
        share = group["weight"] / len(group["params"])
        for field in group["params"]:
            status = results[field]["status"]
            if status == INFO or (field == "humidity" and not is_set(active_limits(config, field))):
                continue                      # not applicable to vehicle health
            possible += share
            parts.append({"field": field, "name": NAMES[field], "weight": share, "status": status})
            if status in POINTS:
                scored += POINTS[status] * share
                total += share
    coverage = round(100 * total / possible) if possible else 0
    score = round(scored / total) if total else None
    statuses = [p["status"] for p in parts]
    enough = coverage >= config["min_coverage"]
    if CRITICAL in statuses:
        overall = "CRITICAL"                  # overrides any score
    elif not enough:
        overall = "INSUFFICIENT DATA"
    elif WARNING in statuses:
        overall = "WARNING"
    else:
        overall = "GOOD"
    band = None
    if score is not None and enough:
        band = "Good" if score >= 85 else "Warning" if score >= 60 else "Poor"
    return {"overall": overall, "score": score if enough else None, "band": band,
            "coverage": coverage, "parts": parts}
