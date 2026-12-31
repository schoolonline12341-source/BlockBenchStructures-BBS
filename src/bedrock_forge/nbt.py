"""Little-endian NBT codec (Bedrock disk format).

Primary spec: https://wiki.bedrock.dev/nbt/mcstructure (Bedrock-OSS/bedrock-wiki).

Bedrock NBT is little-endian. Tag types:
    0 End, 1 Byte, 2 Short, 3 Int, 4 Long, 5 Float, 6 Double,
    7 ByteArray, 8 String, 9 List, 10 Compound, 11 IntArray, 12 LongArray

Framing: root tag type (1 byte) + name length (uint16 LE) + name bytes + payload.
``.mcstructure`` has NO 8-byte Bedrock header (unlike ``level.dat``) but the
root tag type and its (empty) name are still present.

The codec is schemaless and lossless: unknown fields survive a round-trip
byte-for-byte (modulo field ordering, which is preserved by insertion order).
All malformed input raises :class:`NbtError` instead of panicking.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any

# Tag type codes
TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12

TAG_NAMES = {
    TAG_END: "End",
    TAG_BYTE: "Byte",
    TAG_SHORT: "Short",
    TAG_INT: "Int",
    TAG_LONG: "Long",
    TAG_FLOAT: "Float",
    TAG_DOUBLE: "Double",
    TAG_BYTE_ARRAY: "ByteArray",
    TAG_STRING: "String",
    TAG_LIST: "List",
    TAG_COMPOUND: "Compound",
    TAG_INT_ARRAY: "IntArray",
    TAG_LONG_ARRAY: "LongArray",
}


class NbtError(ValueError):
    """Raised on malformed or hostile NBT input. Never a bare panic."""


@dataclass
class NbtTag:
    """A named NBT tag: (type_code, value).

    ``value`` is a plain Python object:
    - Byte/Short/Int/Long: int
    - Float/Double: float
    - String: str
    - ByteArray: bytes
    - IntArray/LongArray: list[int]
    - List: list of values (elements are raw Python values; compounds are dicts)
    - Compound: dict[str, NbtTag]
    """

    type: int
    value: Any

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"NbtTag({TAG_NAMES.get(self.type, self.type)}, {self.value!r})"


# Convenience constructors (used by the mcstructure codec and tests)
def byte(v: int) -> NbtTag:
    # normalize to a signed 8-bit value regardless of input sign
    return NbtTag(TAG_BYTE, ((int(v) + 128) & 0xFF) - 128)


def short(v: int) -> NbtTag:
    return NbtTag(TAG_SHORT, int(v))


def integer(v: int) -> NbtTag:
    return NbtTag(TAG_INT, int(v))


def long(v: int) -> NbtTag:
    return NbtTag(TAG_LONG, int(v))


def float_(v: float) -> NbtTag:
    return NbtTag(TAG_FLOAT, float(v))


def double(v: float) -> NbtTag:
    return NbtTag(TAG_DOUBLE, float(v))


def byte_array(v: bytes) -> NbtTag:
    return NbtTag(TAG_BYTE_ARRAY, bytes(v))


def string(v: str) -> NbtTag:
    return NbtTag(TAG_STRING, str(v))


def list_(elem_type: int, values: list) -> NbtTag:
    return NbtTag(TAG_LIST, (elem_type, list(values)))


def compound(d: dict[str, NbtTag] | None = None) -> NbtTag:
    return NbtTag(TAG_COMPOUND, dict(d or {}))


def int_array(v: list[int]) -> NbtTag:
    return NbtTag(TAG_INT_ARRAY, list(v))


def long_array(v: list[int]) -> NbtTag:
    return NbtTag(TAG_LONG_ARRAY, list(v))


def compound_dict(tag: NbtTag) -> dict[str, NbtTag]:
    """Return the dict for a compound tag, or raise."""
    if tag.type != TAG_COMPOUND:
        raise NbtError(f"expected Compound, got {TAG_NAMES.get(tag.type, tag.type)}")
    return tag.value  # type: ignore[return-value]


def list_values(tag: NbtTag) -> tuple[int, list]:
    """Return (elem_type, values) for a list tag, or raise."""
    if tag.type != TAG_LIST:
        raise NbtError(f"expected List, got {TAG_NAMES.get(tag.type, tag.type)}")
    elem_type, values = tag.value
    return elem_type, values


class _Reader:
    def __init__(self, data: bytes, endian: str = "<"):
        self.data = data
        self.pos = 0
        self.endian = endian  # "<" little (Bedrock), ">" big (Java .schem)

    def remaining(self) -> int:
        return len(self.data) - self.pos

    def read(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise NbtError(f"truncated NBT: need {n} bytes at offset {self.pos}")
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def u8(self) -> int:
        return self.read(1)[0]

    def i8(self) -> int:
        return struct.unpack("b", self.read(1))[0]

    def u16(self) -> int:
        return struct.unpack(self.endian + "H", self.read(2))[0]

    def i16(self) -> int:
        return struct.unpack(self.endian + "h", self.read(2))[0]

    def i32(self) -> int:
        return struct.unpack(self.endian + "i", self.read(4))[0]

    def u32(self) -> int:
        return struct.unpack(self.endian + "I", self.read(4))[0]

    def i64(self) -> int:
        return struct.unpack(self.endian + "q", self.read(8))[0]

    def f32(self) -> float:
        return struct.unpack(self.endian + "f", self.read(4))[0]

    def f64(self) -> float:
        return struct.unpack(self.endian + "d", self.read(8))[0]

    def string(self) -> str:
        n = self.u16()
        raw = self.read(n)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as e:
            raise NbtError(f"invalid UTF-8 string at offset {self.pos - n}: {e}") from e


MAX_NBT_DEPTH = 64  # hostile-input bound: deeply nested compounds/lists rejected


def _read_payload(r: _Reader, tag_type: int, depth: int = 0) -> Any:
    if depth > MAX_NBT_DEPTH:
        raise NbtError(f"NBT nesting deeper than {MAX_NBT_DEPTH}")
    if tag_type == TAG_BYTE:
        return r.i8()
    if tag_type == TAG_SHORT:
        return r.i16()
    if tag_type == TAG_INT:
        return r.i32()
    if tag_type == TAG_LONG:
        return r.i64()
    if tag_type == TAG_FLOAT:
        return r.f32()
    if tag_type == TAG_DOUBLE:
        return r.f64()
    if tag_type == TAG_BYTE_ARRAY:
        n = r.u32()
        if n > 1_000_000_000:
            raise NbtError(f"byte array too large: {n}")
        return r.read(n)
    if tag_type == TAG_STRING:
        return r.string()
    if tag_type == TAG_LIST:
        elem = r.u8()
        n = r.u32()
        if elem == TAG_END:
            if n != 0:
                raise NbtError("list with End element type must be empty")
            return (elem, [])
        if elem not in TAG_NAMES:
            raise NbtError(f"invalid list element type {elem}")
        if n > 100_000_000:
            raise NbtError(f"list too large: {n}")
        values = [_read_payload(r, elem, depth + 1) for _ in range(n)]
        return (elem, values)
    if tag_type == TAG_COMPOUND:
        out: dict[str, NbtTag] = {}
        while True:
            t = r.u8()
            if t == TAG_END:
                break
            if t not in TAG_NAMES or t == TAG_END:
                raise NbtError(f"invalid tag type {t} at offset {r.pos - 1}")
            name = r.string()
            out[name] = NbtTag(t, _read_payload(r, t, depth + 1))
        return out
    if tag_type == TAG_INT_ARRAY:
        n = r.u32()
        if n > 100_000_000:
            raise NbtError(f"int array too large: {n}")
        return [r.i32() for _ in range(n)]
    if tag_type == TAG_LONG_ARRAY:
        n = r.u32()
        if n > 100_000_000:
            raise NbtError(f"long array too large: {n}")
        return [r.i64() for _ in range(n)]
    raise NbtError(f"invalid tag type {tag_type}")


def loads(data: bytes, endian: str = "<") -> NbtTag:
    """Parse a full NBT document (root tag with name) from bytes.

    ``endian`` is ``"<"`` for Bedrock little-endian (default) and ``">"``
    for Java big-endian (used only for ``.schem`` import).
    Raises :class:`NbtError` on malformed input.
    """
    if endian not in ("<", ">"):
        raise NbtError(f"bad endian {endian!r}")
    if not data:
        raise NbtError("empty NBT input")
    r = _Reader(data, endian)
    root_type = r.u8()
    if root_type == TAG_END:
        raise NbtError("root tag cannot be End")
    if root_type not in TAG_NAMES:
        raise NbtError(f"invalid root tag type {root_type}")
    _name = r.string()
    value = _read_payload(r, root_type, 1)
    if r.remaining() != 0:
        raise NbtError(f"trailing {r.remaining()} bytes after root tag")
    return NbtTag(root_type, value)


def load_compound(data: bytes, endian: str = "<") -> dict[str, NbtTag]:
    """Parse and require a compound root; return its dict."""
    root = loads(data, endian)
    return compound_dict(root)


class _Writer:
    def __init__(self, endian: str = "<"):
        self.parts: list[bytes] = []
        self.endian = endian

    def write(self, b: bytes) -> None:
        self.parts.append(b)

    def u8(self, v: int) -> None:
        self.write(struct.pack("B", v & 0xFF))

    def i8(self, v: int) -> None:
        self.write(struct.pack("b", int(v)))

    def u16(self, v: int) -> None:
        self.write(struct.pack(self.endian + "H", int(v)))

    def i16(self, v: int) -> None:
        self.write(struct.pack(self.endian + "h", int(v)))

    def i32(self, v: int) -> None:
        self.write(struct.pack(self.endian + "i", int(v)))

    def u32(self, v: int) -> None:
        self.write(struct.pack(self.endian + "I", int(v)))

    def i64(self, v: int) -> None:
        self.write(struct.pack(self.endian + "q", int(v)))

    def f32(self, v: float) -> None:
        self.write(struct.pack(self.endian + "f", float(v)))

    def f64(self, v: float) -> None:
        self.write(struct.pack(self.endian + "d", float(v)))

    def string(self, s: str) -> None:
        raw = s.encode("utf-8")
        self.u16(len(raw))
        self.write(raw)


def _write_payload(w: _Writer, tag_type: int, value: Any) -> None:
    if tag_type == TAG_BYTE:
        w.i8(int(value))
    elif tag_type == TAG_SHORT:
        w.i16(int(value))
    elif tag_type == TAG_INT:
        w.i32(int(value))
    elif tag_type == TAG_LONG:
        w.i64(int(value))
    elif tag_type == TAG_FLOAT:
        w.f32(float(value))
    elif tag_type == TAG_DOUBLE:
        w.f64(float(value))
    elif tag_type == TAG_BYTE_ARRAY:
        raw = bytes(value)
        w.u32(len(raw))
        w.write(raw)
    elif tag_type == TAG_STRING:
        w.string(str(value))
    elif tag_type == TAG_LIST:
        elem, values = value
        w.u8(elem)
        w.u32(len(values))
        for v in values:
            _write_payload(w, elem, v)
    elif tag_type == TAG_COMPOUND:
        for name, tag in value.items():
            w.u8(tag.type)
            w.string(name)
            _write_payload(w, tag.type, tag.value)
        w.u8(TAG_END)
    elif tag_type == TAG_INT_ARRAY:
        w.u32(len(value))
        for v in value:
            w.i32(int(v))
    elif tag_type == TAG_LONG_ARRAY:
        w.u32(len(value))
        for v in value:
            w.i64(int(v))
    else:
        raise NbtError(f"cannot write tag type {tag_type}")


def dumps(root: NbtTag, endian: str = "<", name: str = "") -> bytes:
    """Serialize a root tag to bytes (type + name + payload)."""
    if endian not in ("<", ">"):
        raise NbtError(f"bad endian {endian!r}")
    w = _Writer(endian)
    w.u8(root.type)
    w.string(name)
    _write_payload(w, root.type, root.value)
    return b"".join(w.parts)


def dumps_compound(d: dict[str, NbtTag], endian: str = "<") -> bytes:
    return dumps(NbtTag(TAG_COMPOUND, d), endian)


# ---------------------------------------------------------------------------
# Deep helpers for working with NBT trees without losing unknown fields.
# ---------------------------------------------------------------------------

def get_compound(parent: dict[str, NbtTag], key: str) -> dict[str, NbtTag] | None:
    tag = parent.get(key)
    if tag is None or tag.type != TAG_COMPOUND:
        return None
    return tag.value  # type: ignore[return-value]


def get_list(parent: dict[str, NbtTag], key: str) -> tuple[int, list] | None:
    tag = parent.get(key)
    if tag is None or tag.type != TAG_LIST:
        return None
    return tag.value  # type: ignore[return-value]


def get_int(parent: dict[str, NbtTag], key: str, default: int | None = None) -> int | None:
    tag = parent.get(key)
    if tag is None:
        return default
    if tag.type not in (TAG_BYTE, TAG_SHORT, TAG_INT, TAG_LONG):
        return default
    return int(tag.value)


def get_string(parent: dict[str, NbtTag], key: str, default: str | None = None) -> str | None:
    tag = parent.get(key)
    if tag is None or tag.type != TAG_STRING:
        return default
    return str(tag.value)


def get_int_list(parent: dict[str, NbtTag], key: str) -> list[int] | None:
    """Read an int list stored as List<Int> (v1) or IntArray (v2)."""
    tag = parent.get(key)
    if tag is None:
        return None
    if tag.type == TAG_INT_ARRAY:
        return list(tag.value)
    if tag.type == TAG_LIST:
        elem, values = tag.value
        if elem == TAG_INT:
            return [int(v) for v in values]
        if elem == TAG_END:
            return []
    return None


def deep_copy_tag(tag: NbtTag) -> NbtTag:
    """Deep-copy an NBT tag (used for session undo snapshots)."""
    if tag.type == TAG_COMPOUND:
        return NbtTag(TAG_COMPOUND, {k: deep_copy_tag(v) for k, v in tag.value.items()})
    if tag.type == TAG_LIST:
        elem, values = tag.value
        new_values = []
        for v in values:
            if elem == TAG_COMPOUND:
                new_values.append({k: deep_copy_tag(t) for k, t in v.items()})
            elif elem == TAG_LIST:
                # nested lists are rare; copy recursively via tag wrapper
                new_values.append(deep_copy_tag(NbtTag(TAG_LIST, v)).value)
            else:
                new_values.append(v)
        return NbtTag(TAG_LIST, (elem, new_values))
    if tag.type in (TAG_INT_ARRAY, TAG_LONG_ARRAY):
        return NbtTag(tag.type, list(tag.value))
    if tag.type == TAG_BYTE_ARRAY:
        return NbtTag(tag.type, bytes(tag.value))
    return NbtTag(tag.type, tag.value)


def tags_equal(a: NbtTag, b: NbtTag) -> bool:
    """Structural equality for round-trip checks (order-insensitive for compounds)."""
    if a.type != b.type:
        return False
    if a.type == TAG_COMPOUND:
        da, db = a.value, b.value
        if set(da.keys()) != set(db.keys()):
            return False
        return all(tags_equal(da[k], db[k]) for k in da)
    if a.type == TAG_LIST:
        ea, va = a.value
        eb, vb = b.value
        if ea != eb or len(va) != len(vb):
            return False
        for x, y in zip(va, vb):
            if ea == TAG_COMPOUND:
                if not tags_equal(NbtTag(TAG_COMPOUND, x), NbtTag(TAG_COMPOUND, y)):
                    return False
            elif x != y:
                return False
        return True
    return a.value == b.value


@dataclass
class NbtStats:
    tags: int = 0
    max_depth: int = 0
    bytes: int = 0


def stats(root: NbtTag) -> NbtStats:
    """Count tags and depth (used to bound hostile input in tests)."""
    s = NbtStats()

    def walk(tag: NbtTag, depth: int) -> None:
        s.tags += 1
        s.max_depth = max(s.max_depth, depth)
        if tag.type == TAG_COMPOUND:
            for v in tag.value.values():
                walk(v, depth + 1)
        elif tag.type == TAG_LIST:
            elem, values = tag.value
            for v in values:
                if elem == TAG_COMPOUND:
                    walk(NbtTag(TAG_COMPOUND, v), depth + 1)
                else:
                    s.tags += 1

    walk(root, 0)
    return s


# Re-export for convenience
__all__ = [
    "TAG_END", "TAG_BYTE", "TAG_SHORT", "TAG_INT", "TAG_LONG", "TAG_FLOAT",
    "TAG_DOUBLE", "TAG_BYTE_ARRAY", "TAG_STRING", "TAG_LIST", "TAG_COMPOUND",
    "TAG_INT_ARRAY", "TAG_LONG_ARRAY", "TAG_NAMES",
    "NbtError", "NbtTag", "NbtStats",
    "byte", "short", "integer", "long", "float_", "double", "byte_array",
    "string", "list_", "compound", "int_array", "long_array",
    "compound_dict", "list_values",
    "loads", "load_compound", "dumps", "dumps_compound",
    "get_compound", "get_list", "get_int", "get_string", "get_int_list",
    "deep_copy_tag", "tags_equal", "stats",
]
