"""Data-only environment declarations shared by packaging and catalog validation."""
import json
import re
import struct
import uuid
import zlib
from typing import NamedTuple

MIN_CLIENT = "0.1.24"  # Earliest reader of existing environment declarations.
MATCH_CLIENT = "0.1.25"  # New weather packages require per-match activation.
FIELDS = {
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
        _weather(data["weather"], FIELDS)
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


# Kept in sync with native/lighting/weather-defaults.json by the contract test.
DEFAULTS = {
    "system_enabled": True, "seasonal_surfaces": True, "calendar_snowfall": False,
    "clock": {"day_of_year": 172, "latitude_deg": 45, "solar_hour": 12,
              "running": False, "advance_season": False},
    "sun": {"override": True, "time_of_day": True},
    "cloud": {"enabled": True, "coverage": 0.48, "feature_scale_m": 55, "thickness_m": 95,
              "vertical_optical_depth": 1.35, "shadow_strength": 0.73,
              "sky_occlusion": 0.22, "sky_floor": 0.86},
    "environment": {"enabled": True, "sky_brightness": 1},
    "precipitation": {"mode": 0, "intensity": 0, "potential": 0, "shutter_s": 0.016666667,
                      "size_scale": 0.75},
    "ground_mist": 0, "water_ice": 0,
}


class Inventory(NamedTuple):
    owner: str | None
    scripts: frozenset[str] = frozenset()
    marker: dict | None = None
    settings_only: bool = False


def loads(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON field")
        return result

    try:
        return json.loads(raw, object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("JSON nesting too deep") from exc


def controls(weather):
    """Expand sparse overrides for display and comparison across members."""
    return {k: (v | weather.get(k, {}) if isinstance(v, dict) else weather.get(k, v))
            for k, v in DEFAULTS.items()}


def _read(stream, offset, length, end):
    if offset + length > end:
        raise ValueError("SGA range outside archive")
    stream.seek(offset)
    data = stream.read(length)
    if len(data) != length:
        raise ValueError("Truncated SGA")
    return data


def _marker(stream, offset, stored, size, storage, end):
    if size > 16384 or stored > 65536:
        raise ValueError("Oversized environment declaration")
    raw = _read(stream, offset, stored, end)
    if storage in (1, 2):
        # The client skips the two-byte wrapper and reads raw DEFLATE.
        decoder = zlib.decompressobj(-zlib.MAX_WBITS)
        try:
            raw = decoder.decompress(raw[2:], size + 1)
        except zlib.error as exc:
            raise ValueError("Invalid compressed environment declaration") from exc
        if not decoder.eof:
            raise ValueError("Invalid environment declaration length")
    elif storage:
        raise ValueError("Use plain or zlib storage for garrison/environment.json")
    if len(raw) != size:
        raise ValueError("Wrong environment declaration size")
    return validate(loads(raw.decode("utf-8")))


def inventory(stream, length):
    """Read v11 directory records and at most one small marker. Never extract or run scripts.

    Opaque legacy packages pass through without environment declarations.
    """
    header = stream.read(428)
    if not header.startswith(b"_ARCHIVE"):
        return Inventory(None)
    if len(header) >= 10 and header[8:10] != b"\x0b\x00":
        return Inventory(None)
    if len(header) < 428:
        raise ValueError("Expected an AoE IV v11 SGA")
    owner = header[12:140].decode("utf-16-le").split("\0", 1)[0]
    base, length_table, data, length_data = struct.unpack_from("<QIQQ", header, 140)
    if (base + length_table > length or data + length_data > length
            or length_table < 44):
        raise ValueError("Invalid or oversized SGA directory")
    # The hash block can dwarf the directory. Read only through the names.
    directory = _read(stream, base, 44, length)
    names, nn = struct.unpack_from("<2I", directory, 24)
    if not 44 <= names + nn <= min(length_table, 128 * 1024 * 1024):
        raise ValueError("Invalid SGA string table")
    table = directory + _read(stream, base + 44, names + nn - 44, length)
    length_table = len(table)
    toc, nt, folders, nd, files, nf, names, nn = struct.unpack_from("<8I", table)
    if (nt > 1024 or nd + nf > 1000000 or toc + nt * 148 > length_table
            or folders + nd * 20 > length_table or files + nf * 30 > length_table
            or names + nn > length_table):
        raise ValueError("Invalid SGA directory counts")

    def name(index):
        start = names + index
        stop = table.find(b"\0", start, min(names + nn, start + 4097))
        if stop < 0:
            raise ValueError("Invalid SGA path")
        return table[start:stop].replace(b"\\", b"/").lower()

    scripts = set()
    marker = None
    visited = set()
    path_bytes = 0
    count = 0
    for i in range(nt):
        alias, _, _, _, _, _, root = struct.unpack_from("<64s64s5I", table, toc + i * 148)
        if alias.partition(b"\0")[0].lower() != b"data":
            continue
        pending = [(root, b"")]
        while pending:
            index, prefix = pending.pop()
            if index >= nd or index in visited:
                raise ValueError("Invalid SGA folder tree")
            visited.add(index)
            label, a, b, first, last = struct.unpack_from("<5I", table, folders + index * 20)
            if index != root:
                prefix += name(label).rsplit(b"/", 1)[-1] + b"/"
            path_bytes += len(prefix)
            if path_bytes > 64 * 1024 * 1024:
                raise ValueError("Oversized SGA folder paths")
            count += last - first
            if (not a <= b <= nd or not first <= last <= nf or count > nf
                    or len(prefix) > 4096 or len(pending) + b - a > nd):
                raise ValueError("Invalid SGA directory range")
            pending.extend((child, prefix) for child in range(a, b))
            for j in range(first, last):
                label, _, offset, stored, size, _, storage, _ = struct.unpack_from(
                    "<IIQIIBBI", table, files + j * 30)
                path = prefix + name(label)
                if offset + stored > length_data:
                    raise ValueError("Invalid SGA file range")
                if path == b"garrison/environment.json":
                    if marker is not None:
                        raise ValueError("Duplicate environment declaration")
                    marker = _marker(stream, data + offset, stored, size, storage, data + length_data)
                elif size and re.fullmatch(rb"scar/(terrainlayout|winconditions)/[a-z0-9_-]{1,259}\.(lua|scar|bin)", path):
                    scripts.add(path.decode("ascii"))
    return Inventory(owner, frozenset(scripts), marker, marker is not None and nf == 1)


class Plan:
    """One package's effective settings, checked at both distribution boundaries."""

    def __init__(self):
        self.weather = {}
        self.projection = None
        self.settings_only = set()
        self.embedded = {}

    @property
    def required(self):
        return bool(self.weather) or self.projection is not None

    def minimum_client(self, pending=None):
        """Include map settings when previewing before a separate map is cooked."""
        if self.weather or any("weather" in value for value in (pending or {}).values()):
            return MATCH_CLIENT
        return MIN_CLIENT if self.required or pending else None

    def add(self, key, facts, declaration=None):
        owner, scripts, marker, only = facts
        if marker is not None:
            self.embedded[key] = marker
            if declaration is not None and not same_declaration(marker, declaration):
                raise ValueError(f"{key}: conflicting embedded and package environment declarations")
            declaration = marker
        if only:
            self.settings_only.add(key)
        if declaration is None:
            return
        if owner is None:
            raise ValueError(f"{key}: environment settings require an AoE IV v11 SGA")
        validate(declaration)
        if "weather" in declaration:
            # Different members can be selected in different matches.
            self.weather[key] = controls(declaration["weather"])
        if "projection" in declaration:
            try:
                uuid.UUID(owner)
            except ValueError as exc:
                raise ValueError(f"{key}: projection needs a cooked archive owner UUID") from exc
            kind, name = next(iter(declaration["projection"].items()))
            if self.projection and self.projection != kind:
                raise ValueError("Cannot combine layout and belt projections")
            self.projection = kind
            paths = ([f"scar/terrainlayout/{name}.lua"] if kind == "layout" else
                     [f"scar/winconditions/{name}.{ext}" for ext in ("scar", "bin")])
            for path in paths:
                if path.lower() not in scripts:
                    raise ValueError(f"{key}: missing or empty data/{path}")


def same_declaration(left, right):
    # Rust compares the two declarations literally (including integer vs float).
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)
