#!/usr/bin/env python3
"""Decide whether one model request may leave the sandbox.

Allows only the fields listed here and refuses everything else, so a feature the provider
adds later is refused until the owner allows it. On any doubt or error, it refuses.

This is the decision only, for the tiny rehearsal model's chat format. The connection to
OpenShell comes later, and so does a real provider's list of fields.

Purpose:
    Holds the only headers that may be sent on, and counts requests against a limit.
    Checks one model request (method, address, content type and body) against a fixed list of allowed
    fields and values. It returns either a clean copy of the body to send, or a short reason code for the refusal.
    It never sends anything itself.

Usage Examples:
    python3 tests/test_request_checker.py    (runs this file's tests)
    python3 -m unittest discover -s tests    (runs every test in the repository)
    From another script: import request_checker, then call check(method, path, content_type, body)

Key Input Dependencies:
    - Python standard library only: json, collections and threading
    - No files, network or programs. The caller supplies the request bytes

Key Functions:
    no_repeats() - Refuses a JSON object that repeats a field name.
    refuse_constant() - Refuses NaN, Infinity and -Infinity in JSON.
    need() - Refuses with a reason code when a condition is false.
    fields() - Requires an object with exactly the listed field names.
    number() - Checks a number is in range, and a whole number when asked.
    text() - Checks a value is a string within a length limit.
    depth() - Refuses JSON nested deeper than the limit.
    plain_data() - Checks a default or an example holds no link.
    schema_types_ok() - Checks a JSON Schema 'type' field is one or more known type names.
    schema_word() - Checks the value type of one allowed JSON Schema keyword.
    schema() - Checks a tool's parameters against a fixed list of schema fields, with no outside links.
    message() - Checks one chat message, by its role.
    tool() - Checks one tool definition that runs inside the sandbox.
    Allowance.__init__() - Starts with nothing used and fixed allowance limits.
    Allowance.take() - Counts one request, its size and its reply limit, and refuses it when a limit is reached.
    limits_for() - Return local or default allowance limits, failing closed to DEFAULT_LIMITS.
    check() - Returns (True, clean body) or (False, reason) for one request.
"""
from __future__ import annotations

import json
import re
import threading
from collections import deque
from collections.abc import Collection, Sequence
from typing import Any, NoReturn, Union

ALLOWED_MODELS = {"tiny"}
METHOD, PATH = "POST", "/v1/chat/completions"
MAX_BYTES = 256 * 1024
MAX_DEPTH = 12
MAX_TOKENS = 4096
TOOL_NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
SCHEMA_TYPES = {"string", "number", "integer", "boolean", "array", "object", "null"}
SCHEMA_STRINGS = {"title": 200, "format": 200, "pattern": 500, "description": 20000}
SCHEMA_NUMBERS = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}
SCHEMA_INTS = {"minLength", "maxLength", "minItems", "maxItems"}
EFFORTS = ("none", "low", "medium", "high")  # how long the model may think first. Hermes always sends one of these
# Send exactly these, never the agent's own headers: a header can switch on a provider's extra features.
# The supervisor adds the real key itself. It isn't here, so it can't leak from here.
SEND_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
# Default limits (remote/unknown providers); text sent also costs money, so its size is limited as well as the reply's.
PER_MINUTE, PER_DAY, TOKENS_PER_DAY, BYTES_PER_DAY = 20, 500, 400_000, 8_000_000
DEFAULT_LIMITS: tuple[int, int, int, int] = (PER_MINUTE, PER_DAY, TOKENS_PER_DAY, BYTES_PER_DAY)
# Higher daily limits for a verified local loopback model backend only (per-minute burst cap stays 20).
LOCAL_PER_MINUTE, LOCAL_PER_DAY, LOCAL_TOKENS_PER_DAY, LOCAL_BYTES_PER_DAY = 20, 2_000, 8_200_000, 100_000_000
LOCAL_LIMITS: tuple[int, int, int, int] = (LOCAL_PER_MINUTE, LOCAL_PER_DAY, LOCAL_TOKENS_PER_DAY, LOCAL_BYTES_PER_DAY)
SCHEMAS = {"items", "additionalProperties", "not"}  # each holds one schema, or true or false
SCHEMA_LISTS, SCHEMA_MAPS = {"anyOf", "oneOf", "allOf"}, {"properties", "$defs", "definitions"}
SCHEMA_WORDS = {"type", "title", "description", "required", "enum", "const", "default", "format", "pattern", "minimum", "maximum",
                "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength", "minItems", "maxItems", "uniqueItems"}


class Refused(Exception):
    """Carries a short reason code. Never put request content in it, because it is logged."""


def no_repeats(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Refuse a repeated field: the checker and the model server could each read a different one.

    Args:
        pairs: The (name, value) pairs of one JSON object, in the order they appear.

    Returns:
        The pairs as a dictionary.

    Raises:
        Refused: With the reason 'repeated_field', when a name appears more than once.
    """
    seen = dict(pairs)
    if len(seen) != len(pairs):
        raise Refused("repeated_field")
    return seen


def refuse_constant(_: str) -> NoReturn:
    """Refuse the JSON words NaN, Infinity and -Infinity, which are not allowed.

    Args:
        _: The word that JSON read, such as NaN.

    Raises:
        Refused: Always, with the reason 'invalid_number'.
    """
    raise Refused("invalid_number")


def need(condition: bool, reason: str) -> None:
    """Refuse with a reason code when a condition is false.

    Args:
        condition: The rule that must be true.
        reason: The short code to refuse with, such as 'missing_field'.

    Raises:
        Refused: With the given reason, when the condition is false.
    """
    if not condition:
        raise Refused(reason)


def fields(value: Any, required: Sequence[str], optional: Sequence[str] = ()) -> None:
    """Require an object with exactly these fields. Names must match exactly, capitals included.

    Args:
        value: The value to check. It must be a JSON object.
        required: The field names that must be present.
        optional: The field names that may be present.

    Raises:
        Refused: With 'wrong_type', 'missing_field' or 'unknown_field' when the object does not match.
    """
    need(isinstance(value, dict), "wrong_type")
    need(set(required) <= set(value), "missing_field")
    need(set(value) <= set(required) | set(optional), "unknown_field")


def number(value: Any, low: float, high: float, whole: bool = False) -> None:
    """Check a number is in range. True and False are not numbers here.

    Args:
        value: The value to check.
        low: The smallest allowed value.
        high: The largest allowed value.
        whole: True to allow only whole numbers.

    Raises:
        Refused: With 'bad_number' when the value is not allowed.
    """
    good = isinstance(value, int) if whole else isinstance(value, (int, float))
    need(good and not isinstance(value, bool) and low <= value <= high, "bad_number")


def text(value: Any, limit: int = MAX_BYTES) -> None:
    """Check a value is a string no longer than the limit.

    Args:
        value: The value to check.
        limit: The longest allowed length, in characters.

    Raises:
        Refused: With 'bad_text' when the value is not a string or is too long.
    """
    need(isinstance(value, str) and len(value) <= limit, "bad_text")


def depth(value: Any, level: int = 0) -> None:
    """Refuse JSON nested deeper than the limit, checking every object and list inside.

    Args:
        value: The JSON value to check.
        level: How deep this value is already. The caller starts at 0.

    Raises:
        Refused: With 'too_deep' when the nesting is more than MAX_DEPTH levels.
    """
    need(level <= MAX_DEPTH, "too_deep")
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        depth(item, level + 1)


# These values are only examples or defaults for the agent's own tool. A real tool may use an object here, such as {}.
def plain_data(value: Any) -> bool:
    """Tell whether a value is only data. A name starting with $ could be read as a link, so it isn't.

    Args:
        value: The JSON value to check. depth() has already limited how deep it goes.

    Returns:
        True when no name in it, at any level, starts with $.
    """
    if isinstance(value, dict):
        return all(not key.startswith("$") and plain_data(item) for key, item in value.items())
    return all(plain_data(item) for item in value) if isinstance(value, list) else True


def schema_types_ok(value: Any) -> bool:
    """Tell whether a JSON Schema 'type' field names one or more valid JSON types.

    Args:
        value: The 'type' field value.

    Returns:
        True when value is a valid type name or non-empty list of valid type names.
    """
    items = [value] if isinstance(value, str) else value
    return isinstance(items, list) and bool(items) and all(isinstance(x, str) and x in SCHEMA_TYPES for x in items)


# Every allowed schema field must hold the kind of value it is meant to.
def schema_word(key: str, item: Any) -> None:
    """Validate the value of one allowed JSON Schema keyword.

    Args:
        key: A schema keyword already confirmed to be in SCHEMA_WORDS.
        item: The value paired with that keyword.

    Raises:
        Refused: With 'wrong_type', 'bad_text' or 'bad_number' when the value shape is unsafe.
    """
    if key in SCHEMA_STRINGS:
        text(item, SCHEMA_STRINGS[key])
    elif key in SCHEMA_NUMBERS:
        need(isinstance(item, (int, float)) and not isinstance(item, bool), "bad_number")
    elif key in SCHEMA_INTS:
        need(isinstance(item, int) and not isinstance(item, bool) and item >= 0, "bad_number")
    elif key == "type":
        need(schema_types_ok(item), "wrong_type")
    elif key == "required":
        need(isinstance(item, list) and all(isinstance(x, str) and len(x) <= 200 for x in item), "wrong_type")
    elif key == "uniqueItems":
        need(isinstance(item, bool), "wrong_type")
    elif key == "enum":
        need(isinstance(item, list), "wrong_type")
        need(plain_data(item), "outside_reference")
    else:  # const or default
        need(plain_data(item), "outside_reference")


# A schema field nobody listed could be one the provider acts on, so it is refused like any other unknown field.
def schema(value: Any) -> None:
    """Check a tool's parameters. Only listed schema fields pass, and a link may only point inside the definition.

    Args:
        value: One schema: an object, or true or false. Every schema inside it is checked too.

    Raises:
        Refused: With 'wrong_type', 'unknown_field', or 'outside_reference' for a link or address to somewhere else.
    """
    if isinstance(value, bool):
        return
    need(isinstance(value, dict), "wrong_type")
    for key, item in value.items():
        if key == "$ref":
            need(isinstance(item, str) and item.startswith("#"), "outside_reference")
        elif key in SCHEMAS:
            schema(item)
        elif key in SCHEMA_LISTS or key in SCHEMA_MAPS:
            need(isinstance(item, list if key in SCHEMA_LISTS else dict), "wrong_type")
            for part in item if isinstance(item, list) else item.values():
                schema(part)
        else:
            need(key not in ("$schema", "$id", "id", "$dynamicRef", "$recursiveRef"), "outside_reference")
            need(key in SCHEMA_WORDS, "unknown_field")
            schema_word(key, item)


# Each role lists its fields; a new role or field is refused until someone adds it here.
def message(value: Any) -> None:
    """Check one chat message, by its role.

    Args:
        value: One item from the messages list.

    Raises:
        Refused: With the reason for the first rule that fails, such as 'bad_role' or 'bad_tool'.
    """
    need(isinstance(value, dict), "wrong_type")
    role = value.get("role")
    if role in ("system", "user"):
        fields(value, ["role", "content"])
    elif role == "assistant":
        fields(value, ["role"], ["content", "reasoning_content", "tool_calls"])
        need(value.get("content") is not None or value.get("tool_calls"), "missing_field")
    elif role == "tool":
        fields(value, ["role", "content", "tool_call_id"])
        text(value["tool_call_id"], 200)
    else:
        raise Refused("bad_role")
    # Plain text only. A list could carry an image or file by web address. Only an assistant message with tool calls may have none.
    if role != "assistant" or value.get("content") is not None:
        text(value["content"])
    if role == "assistant" and value.get("reasoning_content") is not None:
        text(value["reasoning_content"])
    if "tool_calls" in value:
        need(isinstance(value["tool_calls"], list), "wrong_type")
        for call in value["tool_calls"]:
            fields(call, ["id", "type", "function"])
            need(call["type"] == "function", "bad_tool")
            text(call["id"], 200)
            fields(call["function"], ["name", "arguments"])
            text(call["function"]["name"], 200)
            text(call["function"]["arguments"])


def tool(value: Any) -> None:
    """Allow tools that run in the sandbox. Refuse any tool the provider would run itself.

    Args:
        value: One item from the tools list.

    Raises:
        Refused: With the reason for the first rule that fails, such as 'bad_tool' or 'outside_reference'.
    """
    fields(value, ["type", "function"])
    need(value["type"] == "function", "bad_tool")
    fields(value["function"], ["name"], ["description", "parameters"])
    name = value["function"]["name"]
    need(isinstance(name, str) and bool(TOOL_NAME.fullmatch(name)), "bad_text")
    text(value["function"].get("description", ""), 20000)
    need(isinstance(value["function"].get("parameters", {}), dict), "wrong_type")
    schema(value["function"].get("parameters", {}))


def limits_for(provider_kind: str | None) -> tuple[int, int, int, int]:
    """Return allowance limits for a provider kind, failing closed to DEFAULT_LIMITS.

    Args:
        provider_kind: Provider classification; only exact 'local' selects LOCAL_LIMITS.

    Returns:
        Four-tuple of (per_minute, per_day, tokens_per_day, bytes_per_day).
    """
    return LOCAL_LIMITS if provider_kind == "local" else DEFAULT_LIMITS


# The provider's own spending limit is still needed: this count starts again when the checker restarts.
class Allowance:
    """Counts the requests sent on, and refuses more than the limits allow."""

    # Validates any caller-supplied tuple so malformed limits never weaken enforcement.
    def __init__(self, limits: tuple[int, int, int, int] | None = None) -> None:
        """Start with nothing used and fixed allowance limits.

        Args:
            limits: Optional (per_minute, per_day, tokens_per_day, bytes_per_day) tuple.
                Defaults to DEFAULT_LIMITS when omitted.
        """
        if limits is not None and (
            not isinstance(limits, tuple)
            or len(limits) != 4
            or any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in limits)
        ):
            raise ValueError("limits must be four positive whole numbers")
        self.limits: tuple[int, int, int, int] = DEFAULT_LIMITS if limits is None else limits
        self.used: deque = deque()  # (time, tokens, bytes) for each request in the last day
        self.lock = threading.Lock()  # two requests at once must not both take the last place

    # The oldest requests are dropped first, so the count always covers the last day.
    def take(self, clean_body: bytes, now: float) -> tuple[bool, str]:
        """Count one request that check() has passed, or refuse it when a limit is reached.

        Args:
            clean_body: The body from check(). Its size and its max_tokens are counted, because both cost money.
            now: The time in seconds, from a clock that never goes back, such as time.monotonic().

        Returns:
            (True, "") when the request may go, or (False, the reason code).
        """
        try:
            tokens = json.loads(clean_body)["max_tokens"]
            per_minute, per_day, tokens_per_day, bytes_per_day = self.limits
            with self.lock:
                while self.used and self.used[0][0] <= now - 86400:
                    self.used.popleft()
                need(sum(when > now - 60 for when, _, _ in self.used) < per_minute, "too_many_this_minute")
                need(len(self.used) < per_day, "too_many_today")
                need(sum(spent for _, spent, _ in self.used) + tokens <= tokens_per_day, "too_many_tokens_today")
                need(sum(size for _, _, size in self.used) + len(clean_body) <= bytes_per_day, "too_much_text_today")
                self.used.append((now, tokens, len(clean_body)))
            return True, ""
        except Refused as error:
            return False, str(error)
        except Exception:  # any surprise is a refusal, never a pass
            return False, "checker_error"


# The first failing rule stops the check, so only the clean body it returns is ever sent on.
def check(method: str, path: str, content_type: str, body: bytes,
          models: Collection[str] | None = None) -> tuple[bool, Union[bytes, str]]:
    """Return (True, clean_body) or (False, reason). Send clean_body, never the original.

    Args:
        method: The HTTP method of the request, which must be POST.
        path: The address path of the request, which must be the chat address.
        content_type: The Content-Type header of the request.
        body: The raw request body.
        models: Allowed model names. Defaults to ALLOWED_MODELS when omitted.

    Returns:
        (True, the clean JSON body as bytes) when the request passes, or (False, the reason code as text).
    """
    allowed = ALLOWED_MODELS if models is None else models
    try:
        need(method == METHOD and path == PATH, "wrong_address")
        need(content_type.lower().replace(" ", "") in ("application/json", "application/json;charset=utf-8"), "wrong_content_type")
        need(isinstance(body, bytes) and len(body) <= MAX_BYTES, "too_big")
        data = json.loads(body.decode("utf-8"), object_pairs_hook=no_repeats, parse_constant=refuse_constant)
        depth(data)
        fields(data, ["model", "messages"], ["max_tokens", "temperature", "top_p", "stream", "tools", "stop", "reasoning_effort"])
        need(isinstance(data["model"], str) and data["model"] in allowed, "wrong_model")
        need(isinstance(data["messages"], list) and data["messages"], "wrong_type")
        for item in data["messages"]:
            message(item)
        number(data.setdefault("max_tokens", MAX_TOKENS), 1, MAX_TOKENS, whole=True)
        number(data.get("temperature", 0), 0, 2)
        number(data.get("top_p", 1), 0, 1)
        need(isinstance(data.get("stream", False), bool), "wrong_type")
        need(data.get("reasoning_effort", "none") in EFFORTS, "bad_effort")
        need(isinstance(data.get("tools", []), list), "wrong_type")
        for item in data.get("tools", []):
            tool(item)
        stop = data.get("stop", [])
        need(isinstance(stop, list) and len(stop) <= 4, "wrong_type")
        for item in stop:
            text(item, 200)
        # Write it out again, so the model server can't read it differently from this check.
        clean = json.dumps(data, allow_nan=False).encode()
        need(len(clean) <= MAX_BYTES, "too_big")
        return True, clean
    except Refused as error:
        return False, str(error)
    except (UnicodeDecodeError, ValueError):
        return False, "invalid_json"
    except Exception:  # any surprise is a refusal, never a pass
        return False, "checker_error"
