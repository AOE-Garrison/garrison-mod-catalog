"""Data-only environment declarations shared by packaging and catalog validation."""
import re

MIN_CLIENT = "0.1.24"
_FIELDS = {
    "system_enabled": bool, "seasonal_surfaces": bool, "calendar_snowfall": bool,
    "ground_mist": (0, 1), "water_ice": (0, 1),
    "clock": {"day_of_year": (1, 366), "latitude_deg": (-90, 90), "solar_hour": (0, 24),
              "running": bool, "advance_season": bool},
    "sun": {"override": bool, "time_of_day": bool},
    "cloud": {"enabled": bool, "coverage": (0, 1), "feature_scale_m": (25, 100000),
              "thickness_m": (1, 10000), "vertical_optical_depth": (0, 30),
              "shadow_strength": (0, 1), "sky_occlusion": (0, 1), "sky_floor": (0, 1)},
    "environment": {"enabled": bool, "sky_brightness": (0, 8)},
    "precipitation": {"mode": (0, 4), "intensity": (0, 1), "potential": (0, 1),
                      "shutter_s": (1 / 240, 0.25), "size_scale": (0.25, 2)},
}


def _weather(data, fields, prefix="weather"):
    if not isinstance(data, dict) or set(data) - fields.keys():
        raise ValueError(f"Unknown or invalid {prefix} settings")
    for key, value in data.items():
        spec = fields[key]
        path = f"{prefix}.{key}"
        if isinstance(spec, dict):
            _weather(value, spec, path)
        elif spec is bool:
            if type(value) is not bool:
                raise ValueError(f"Expected boolean {path}")
        elif (type(value) not in (int, float) or not spec[0] <= value <= spec[1]
              or (key in ("solar_hour", "day_of_year") and value == spec[1])
              or (key == "mode" and type(value) is not int)):
            raise ValueError(f"Invalid {path}, expected {spec}")


def validate(data):
    if (not isinstance(data, dict) or data.get("schema") != "garrison.environment/v1"
            or not set(data) & {"weather", "projection"}
            or set(data) - {"schema", "weather", "projection"}):
        raise ValueError("Expected garrison.environment/v1 with weather or projection")
    if "weather" in data:
        _weather(data["weather"], _FIELDS)
        rain = data["weather"].get("precipitation", {})
        limit = {1: 1 / 12, 3: 1 / 30, 4: 1 / 30}.get(rain.get("mode"), 0.25)
        if rain.get("shutter_s", 1 / 60) > limit:
            raise ValueError("Shutter too long for precipitation mode")
    if "projection" in data:
        projection = data["projection"]
        if (not isinstance(projection, dict) or len(projection) != 1
                or set(projection) - {"layout", "belt_mode"}
                or not isinstance(name := next(iter(projection.values())), str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,259}", name)):
            raise ValueError("Expected one projection layout or belt_mode basename")
    return data


def for_members(data, keys):
    if not isinstance(data, dict) or not data or set(data) - set(keys):
        raise ValueError("Map environment settings to one or more packaged archive keys")
    return {key: validate(value) for key, value in data.items()}
