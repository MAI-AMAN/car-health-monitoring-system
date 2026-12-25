"""Reference ranges. Nothing here is a universal automotive limit.

A parameter without a range is reported as "Insufficient Data", never as normal.
Limits are {low_critical, low_warning, high_warning, high_critical}; any may be None.
"""
import copy

NAMES = {
    "temperature": "Temperature", "humidity": "Humidity", "voltage": "Voltage",
    "current": "Current", "vibration": "Vibration", "gas_adc": "Gas sensor",
    "left_distance": "Left distance", "right_distance": "Right distance",
}
UNITS = {
    "temperature": "°C", "humidity": "%", "voltage": "V", "current": "A",
    "vibration": "%", "gas_adc": "ADC", "left_distance": "cm", "right_distance": "cm",
}
GROUPS = {   # design values from the brief, not automotive standards
    "electrical": {"name": "Electrical", "weight": 30, "params": ["voltage", "current"]},
    "temperature": {"name": "Temperature", "weight": 25, "params": ["temperature"]},
    "vibration": {"name": "Vibration", "weight": 20, "params": ["vibration"]},
    "gas": {"name": "Gas", "weight": 15, "params": ["gas_adc"]},
    "other": {"name": "Humidity", "weight": 10, "params": ["humidity"]},
}
LIMIT_KEYS = ("low_critical", "low_warning", "high_warning", "high_critical")
BY_ENGINE = ("voltage", "current")       # these need one range per engine state
BY_BASELINE = ("vibration", "gas_adc")   # these compare with a recorded baseline


def limits(lc=None, lw=None, hw=None, hc=None):
    return dict(zip(LIMIT_KEYS, (lc, lw, hw, hc)))


# What each choice in Setup fills in. Every number stays editable.
PRESETS = {
    "voltage": {
        "none": {"name": "Not chosen", "off": limits(), "running": limits()},
        # 12.4 / 13.7 / 14.7 / 15.0 V come from the brief (RAC guidance).
        # 13.0 / 11.8 / 12.6 V are starting points chosen for this project.
        "battery12": {"name": "12 V lead-acid battery",
                      "off": limits(11.8, 12.4, 13.0, None),
                      "running": limits(12.6, 13.7, 14.7, 15.0)},
        "rail": {"name": "Another supply rail", "off": limits(), "running": limits()},
    },
    "current": {
        "none": {"name": "Not chosen", "off": limits(), "running": limits()},
        "circuit": {"name": "One monitored circuit", "off": limits(), "running": limits()},
    },
    "temperature": {
        "none": {"name": "Not chosen", "any": limits()},
        "ambient": {"name": "Cabin or ambient air", "any": limits(None, None, 45, 60)},
        "coolant": {"name": "Engine coolant", "any": limits(None, None, 105, 115)},
        "other": {"name": "Another location", "any": limits()},
    },
}

DEFAULTS = {
    "engine": "off",
    "stale_after": 5,
    "obstacle_cm": 30,
    "voltage_sustain": 10,     # seconds above the critical limit before it counts
    "min_coverage": 60,        # % of the health weight that must have valid data
    "sources": {"voltage": "none", "current": "none", "temperature": "none"},
    "baselines": {"vibration": None, "gas_adc": None},
    "labels": {},
    "limits": {
        "temperature": {"any": limits()}, "humidity": {"any": limits()},
        "voltage": {"off": limits(), "running": limits()},
        "current": {"off": limits(), "running": limits()},
        "vibration": {"any": limits()}, "gas_adc": {"any": limits()},
    },
}


def demo_config():
    """Settings for the simulator only. Never used with a real ESP32."""
    c = copy.deepcopy(DEFAULTS)
    c["engine"] = "running"
    c["sources"] = {"voltage": "battery12", "current": "circuit", "temperature": "ambient"}
    c["limits"]["voltage"] = {k: dict(PRESETS["voltage"]["battery12"][k]) for k in ("off", "running")}
    c["limits"]["current"] = {"off": limits(None, None, 0.1, 0.5), "running": limits(None, None, 6, 9)}
    c["limits"]["temperature"]["any"] = dict(PRESETS["temperature"]["ambient"]["any"])
    c["baselines"] = {"vibration": 18, "gas_adc": 620}
    c["limits"]["vibration"]["any"] = limits(None, None, 30, 50)
    c["limits"]["gas_adc"]["any"] = limits(None, None, 900, 1600)
    return c


def active_limits(config, field):
    table = config["limits"].get(field, {})
    return table.get(config["engine"]) if field in BY_ENGINE else table.get("any")


def is_set(lim):
    return bool(lim) and any(lim[k] is not None for k in LIMIT_KEYS)


def _number(value, what, low=-1e6, high=1e6):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{what} must be a number")
    return value


def merge(config, change):
    """Apply a change from Setup. Raises ValueError with a message for the user."""
    if not isinstance(change, dict):
        raise ValueError("Settings must be an object")
    new = copy.deepcopy(config)
    if "engine" in change:
        if change["engine"] not in ("off", "running"):
            raise ValueError("Engine must be off or running")
        new["engine"] = change["engine"]
    for key, low, high in (("stale_after", 1, 600), ("obstacle_cm", 2, 400),
                           ("voltage_sustain", 0, 600), ("min_coverage", 1, 100)):
        if key in change:
            value = _number(change[key], key.replace("_", " "), low, high)
            if value is None:
                raise ValueError(f"{key.replace('_', ' ')} cannot be empty")
            new[key] = value
    for field, choice in (change.get("sources") or {}).items():
        if choice not in PRESETS.get(field, {}):
            raise ValueError("Unknown measuring point")
        new["sources"][field] = choice
    for field, value in (change.get("baselines") or {}).items():
        if field not in BY_BASELINE:
            raise ValueError("Unknown baseline")
        new["baselines"][field] = _number(value, "Baseline", 0)
    for field, label in (change.get("labels") or {}).items():
        if field not in NAMES or not isinstance(label, str) or len(label) > 40:
            raise ValueError("Serial labels must be 40 characters or fewer")
        new["labels"][field] = label.strip()
    for field, states in (change.get("limits") or {}).items():
        if field not in new["limits"]:
            raise ValueError("Unknown parameter")
        for state, lim in states.items():
            if state not in new["limits"][field]:
                raise ValueError("Unknown engine state")
            row = {k: _number(lim.get(k), f"{NAMES[field]} limit") for k in LIMIT_KEYS}
            given = [row[k] for k in LIMIT_KEYS if row[k] is not None]
            if given != sorted(given):
                raise ValueError(f"{NAMES[field]} limits must rise from left to right")
            new["limits"][field][state] = row
    return new
