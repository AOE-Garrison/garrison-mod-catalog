"""Data-only SGA and environment checks shared by packaging and the catalog."""
import hashlib
import json
import re
import struct
import uuid
import zlib
from typing import NamedTuple

MIN_CLIENT = "0.1.24"  # Earliest reader of existing environment declarations.
MATCH_CLIENT = "0.1.25"  # New weather packages require per-match activation.
# Lobby scripts and UI pages (garrison/lobby/, garrison/ui/) are read only by the
# agent that came with 0.2; an older client would install the mod and skip them.
LOBBY_CLIENT = "0.2.0"
# The generated 0.2 runtime always carries Result. Hand-assembled archives
# sometimes include only garrison.scar, so also identify its call protocol.
BRIDGE_CLIENT = "0.2.0"
BRIDGE_MODULE = "scar/garrison/modules/result.scar"
BRIDGE_PATHS = (BRIDGE_MODULE.encode("ascii"), b"scar/garrison/modules/result.bin")
TRANSPORT_PATHS = (b"scar/garrison/garrison.scar", b"scar/garrison/garrison.bin")
CALL_PROTOCOL = b"garrison.call/v2"
LOBBY_PREFIXES = (b"garrison/lobby/", b"garrison/ui/")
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
    lobby: bool = False
    bridge: bool = False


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


def _versioned_transport(stream, offset, stored, size, storage, end):
    """Recognize the protocol tag in one bounded transport. Never execute it."""
    # The current bridge is under 24 KiB. Unknown or oversized transports get
    # the conservative floor. No per-script scan or unbounded decompression.
    if max(stored, size) > 256 * 1024 or storage not in (0, 1, 2):
        return True
    raw = _read(stream, offset, stored, end)
    if storage:
        decoder = zlib.decompressobj(-zlib.MAX_WBITS)
        try:
            raw = decoder.decompress(raw[2:], size + 1)
        except zlib.error:
            return True
        if not decoder.eof:
            return True
    return len(raw) != size or CALL_PROTOCOL in raw


_FILE = struct.Struct("<IIQIIBBI")
_CHUNK = 1024 * 1024


def _verify_files(stream, table, files, count, base, directory_size, data, data_size):
    """Check the stored bytes in physical order, including non-data TOCs.

    A ZIP stream can rewind all the way to its start on a backwards seek.
    Keep the small block hashes in memory and make one forward pass over
    member data. Do not inflate textures, sounds or other SGA payloads.
    """
    hashes, length, block = struct.unpack_from("<3I", table, 32)
    if length and (hashes < len(table) or hashes + length > directory_size or length > 64 * 1024 * 1024):
        raise ValueError("Invalid or oversized SGA hash table")
    recorded = _read(stream, base + hashes, length, base + directory_size) if length else b""
    records = range(files, files + count * _FILE.size, _FILE.size)
    end = hash_bytes = 0
    for pos in sorted(records, key=lambda p: struct.unpack_from("<Q", table, p + 8)[0]):
        _, start, offset, stored, size, check, storage, crc = _FILE.unpack_from(table, pos)
        if offset + stored > data_size or (stored and offset < end):
            raise ValueError("Invalid or overlapping SGA file range")
        if not storage and stored != size:
            raise ValueError("Invalid uncompressed SGA file length")
        end = max(end, offset + stored)
        # Version 11 uses 4 for SHA1Blocks. Even an empty file has a block.
        if check == 4:
            if not block:
                raise ValueError("Missing SGA block size")
            blocks = max(1, (stored + block - 1) // block)
            hash_bytes += blocks * 20
            if hash_bytes > len(recorded) or start + blocks * 20 > len(recorded):
                raise ValueError("Missing SGA member hashes")
        else:
            blocks = 1
        if not crc and check != 4:
            continue
        if stored:
            stream.seek(data + offset)
        remainder = stored
        actual = 0
        for i in range(blocks):
            digest = hashlib.sha1(usedforsecurity=False) if check == 4 else None
            left = min(remainder, block) if digest else remainder
            while left:
                chunk = stream.read(min(_CHUNK, left))
                if not chunk:
                    raise ValueError("Truncated SGA member")
                if digest:
                    digest.update(chunk)
                actual = zlib.crc32(chunk, actual)
                left -= len(chunk)
                remainder -= len(chunk)
            if digest and digest.digest() != recorded[start + i * 20:start + (i + 1) * 20]:
                raise ValueError("SGA member SHA1 block mismatch")
        if crc and actual != crc:
            raise ValueError("SGA member CRC32 mismatch")


def inventory(stream, length):
    """Verify v11 member data and read environment and script requirements.

    Opaque legacy packages pass through without environment declarations.
    """
    if not length:
        raise ValueError("Empty SGA archive")
    header = stream.read(428)
    if not header.startswith(b"_ARCHIVE"):
        return Inventory(None)
    if len(header) >= 10 and header[8:10] != b"\x0b\x00":
        return Inventory(None)
    if len(header) < 428:
        raise ValueError("Expected an AoE IV v11 SGA")
    owner = header[12:140].decode("utf-16-le").split("\0", 1)[0]
    base, length_table, data, length_data = struct.unpack_from("<QIQQ", header, 140)
    if (min(base, data) < 428 or base + length_table > length or data + length_data > length
            or (base < data + length_data and data < base + length_table)
            or length_table < 44):
        raise ValueError("Invalid or oversized SGA directory")
    # Read only through the names before checking the hash table bounds.
    directory = _read(stream, base, 44, length)
    names, nn = struct.unpack_from("<2I", directory, 24)
    if not 44 <= names + nn <= min(length_table, 128 * 1024 * 1024):
        raise ValueError("Invalid SGA string table")
    table = directory + _read(stream, base + 44, names + nn - 44, length)
    toc, nt, folders, nd, files, nf, names, nn = struct.unpack_from("<8I", table)
    if not nt or not nd or not nf:
        raise ValueError("Empty SGA archive")
    if (nt > 1024 or nd + nf > 1000000 or toc + nt * 148 > len(table)
            or folders + nd * 20 > len(table) or files + nf * _FILE.size > len(table)):
        raise ValueError("Invalid SGA directory counts")

    def name(index):
        start = names + index
        stop = table.find(b"\0", start, min(names + nn, start + 4097))
        if stop < 0:
            raise ValueError("Invalid SGA path")
        return table[start:stop].replace(b"\\", b"/").lower()

    scripts = set()
    marker = None
    lobby = False
    bridge = False
    transport = None
    visited = set()
    seen = bytearray(nf)
    path_bytes = 0
    count = 0
    for i in range(nt):
        alias, _, _, _, _, _, root = struct.unpack_from("<64s64s5I", table, toc + i * 148)
        is_data = alias.partition(b"\0")[0].lower() == b"data"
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
                if seen[j]:
                    raise ValueError("Repeated SGA file index")
                seen[j] = 1
                label, _, offset, stored, size, _, storage, _ = _FILE.unpack_from(table, files + j * _FILE.size)
                path = prefix + name(label)
                if offset + stored > length_data:
                    raise ValueError("Invalid SGA file range")
                if not is_data:
                    continue
                if path == b"garrison/environment.json":
                    if marker is not None:
                        raise ValueError("Duplicate environment declaration")
                    marker = _marker(stream, data + offset, stored, size, storage, data + length_data)
                elif size and path in BRIDGE_PATHS:
                    bridge = True
                elif size and path in TRANSPORT_PATHS:
                    if transport is not None:
                        bridge = True  # Multiple representations cannot prove a 0.1-only runtime.
                    transport = (data + offset, stored, size, storage, data + length_data)
                elif size and path.startswith(LOBBY_PREFIXES):
                    lobby = True
                elif size and re.fullmatch(rb"scar/(terrainlayout|winconditions)/[a-z0-9_-]{1,259}\.(lua|scar|bin)", path):
                    scripts.add(path.decode("ascii"))
    if count != nf:
        raise ValueError("Unreachable SGA members")
    _verify_files(stream, table, files, nf, base, length_table, data, length_data)
    if not bridge and transport:
        bridge = _versioned_transport(stream, *transport)
    return Inventory(owner, frozenset(scripts), marker, marker is not None and nf == 1, lobby, bridge)


class Plan:
    """One package's effective settings, checked at both distribution boundaries."""

    def __init__(self):
        self.weather = {}
        self.projection = None
        self.settings_only = set()
        self.embedded = {}
        self.lobby = False
        self.bridge = False

    @property
    def required(self):
        return bool(self.weather) or self.projection is not None

    def minimum_client(self, pending=None):
        """Include map settings when previewing before a separate map is cooked."""
        if self.bridge:
            return BRIDGE_CLIENT
        if self.lobby:
            return LOBBY_CLIENT
        if self.weather or any("weather" in value for value in (pending or {}).values()):
            return MATCH_CLIENT
        return MIN_CLIENT if self.required or pending else None

    def add(self, key, facts, declaration=None):
        owner, scripts, marker, only = facts[:4]
        self.lobby |= bool(getattr(facts, "lobby", False))
        self.bridge |= bool(getattr(facts, "bridge", False))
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
