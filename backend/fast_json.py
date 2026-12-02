"""
Ultra-fast JSON encoder/decoder helper: prefers orjson (Rust), then ujson, then stdlib json.
Safe drop-in across backend responses, webhook parsing, cache fingerprinting, and bot HTTP client.
"""

from __future__ import annotations

import json
from typing import Any

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover
    _orjson = None

try:
    import ujson as _ujson
except ImportError:  # pragma: no cover
    _ujson = None

if _orjson is not None:
    JSON_BACKEND = "orjson"

    def dumps_bytes(obj: Any) -> bytes:
        return _orjson.dumps(obj)

    def dumps_str(obj: Any) -> str:
        return _orjson.dumps(obj).decode("utf-8")

    def loads(data: bytes | bytearray | memoryview | str) -> Any:
        return _orjson.loads(data)

elif _ujson is not None:
    JSON_BACKEND = "ujson"

    def dumps_bytes(obj: Any) -> bytes:
        return _ujson.dumps(obj, ensure_ascii=False).encode("utf-8")

    def dumps_str(obj: Any) -> str:
        return _ujson.dumps(obj, ensure_ascii=False)

    def loads(data: bytes | bytearray | memoryview | str) -> Any:
        if isinstance(data, (bytes, bytearray, memoryview)):
            return _ujson.loads(bytes(data).decode("utf-8"))
        return _ujson.loads(data)

else:
    JSON_BACKEND = "json"

    def dumps_bytes(obj: Any) -> bytes:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def dumps_str(obj: Any) -> str:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    def loads(data: bytes | bytearray | memoryview | str) -> Any:
        if isinstance(data, (bytes, bytearray, memoryview)):
            return json.loads(bytes(data).decode("utf-8"))
        return json.loads(data)
