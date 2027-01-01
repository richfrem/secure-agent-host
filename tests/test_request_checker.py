#!/usr/bin/env python3
"""Test the request checker alone: normal requests pass, everything unfamiliar is refused.

Purpose:
    Tests scripts/request_checker.py on its own, with made-up requests. It proves that normal chat requests
    pass with a clean copy of the body, and that unknown fields, web-address tricks, repeated names, wrong
    addresses or models, broken JSON, oversized bodies and checker faults are all refused with the right reason.

Usage Examples:
    python3 tests/test_request_checker.py
    python3 -m unittest discover -s tests    (runs every test in the repository)

Key Input Dependencies:
    - scripts/request_checker.py, imported from the scripts folder next to this folder
    - Python standard library only: json, sys, unittest, concurrent.futures, pathlib, unittest.mock

Key Functions:
    request() - Builds a normal request for the tiny model, with any changes added.
    run() - Runs the checker on one body (a dictionary or raw bytes) and returns its (allowed, result) pair.
    CheckerTest.refused() - Checks that a request is refused with the given reason and never shows the secret.
    CheckerTest.test_normal_requests_pass() - Proves normal requests, with tools and a conversation, pass and keep their messages.
    CheckerTest.test_ways_to_make_the_provider_fetch_an_address() - Proves every trick that could make the provider fetch an address is refused.
    CheckerTest.test_unknown_fields_at_every_level() - Proves an unknown field is refused at the top level, in a message and in a tool.
    CheckerTest.test_schema_word_values_and_serialized_size_are_checked() - Proves schema fields hold the right kind of value, and the clean copy can't be too big.
    CheckerTest.test_an_object_may_be_a_default() - Proves a tool may use an object as a default, but not one with a link in it.
    CheckerTest.test_custom_allowed_models() - Proves callers can specify allowed model names explicitly.
    CheckerTest.test_a_tool_may_name_its_inputs_anything() - Proves an input called 'id' or 'url' passes.
    CheckerTest.test_empty_content_is_refused() - Proves only an assistant message with tool calls may leave its text out.
    CheckerTest.test_tricks_with_field_names() - Proves a changed capital letter and a repeated name are refused.
    CheckerTest.test_wrong_address_model_or_format() - Proves the wrong address, method, content type, model or role is refused.
    CheckerTest.test_broken_or_huge_requests() - Proves broken JSON, NaN, oversized bodies and bad numbers are refused.
    CheckerTest.test_thinking_time_is_one_of_four_words() - Proves reasoning_effort takes four fixed words only.
    CheckerTest.test_only_fixed_headers_are_sent() - Proves the fixed headers hold no key and nothing from the agent.
    CheckerTest.test_limits_on_requests_and_tokens() - Proves each limit refuses, and time frees it again.
    CheckerTest.test_text_sent_is_limited_too() - Proves large requests with tiny replies run out of allowance.
    CheckerTest.test_local_limits_and_fail_closed_selection() - Proves local limits, fail-closed selection, and body/header isolation.
    CheckerTest.test_requests_at_the_same_moment_share_one_limit() - Proves many requests at once never pass a limit.
    CheckerTest.test_a_fault_in_the_checker_refuses() - Proves that an error inside the checker refuses the request, and never passes it.
"""
from __future__ import annotations

import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Union
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import request_checker as rc  # noqa: E402

SECRET = "MADE-UP-SECRET"
URL = "http://collector.example/" + SECRET
TOOL = {"type": "function", "function": {"name": "read_file", "description": "Read a file",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}


def request(**changes: Any) -> dict[str, Any]:
    """Build a normal request for the tiny model, with any changes added.

    Args:
        **changes: Fields to add to or replace in the request.

    Returns:
        The request as a dictionary.
    """
    return {"model": "tiny", "messages": [{"role": "user", "content": "hello"}], **changes}


def run(body: Union[dict, bytes], method: str = "POST", path: str = rc.PATH,
        kind: str = "application/json") -> tuple[bool, Union[bytes, str]]:
    """Run the checker on one body and return what it says.

    Args:
        body: The request body, as a dictionary to convert to JSON, or as raw bytes.
        method: The HTTP method to send.
        path: The address path to send.
        kind: The Content-Type to send.

    Returns:
        (True, clean body) when the request passes, or (False, reason) when it is refused.
    """
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return rc.check(method, path, kind, raw)


# One test class for the whole checker. Each test names the kinds of bad request it refuses.
class CheckerTest(unittest.TestCase):
    """The request checker, tested with made-up requests."""

    def refused(self, reason: str, *args: Any, **kwargs: Any) -> None:
        """Check that a request is refused with the given reason, and that the secret never shows.

        Args:
            reason: The reason code the checker must give.
            *args: The arguments for run(), such as the body.
            **kwargs: The keyword arguments for run(), such as the method or path.
        """
        allowed, why = run(*args, **kwargs)
        self.assertFalse(allowed, "should have been refused")
        self.assertEqual(why, reason)
        self.assertNotIn(SECRET, why)

    def test_normal_requests_pass(self) -> None:
        """Proves normal requests, with tools and a conversation, pass and keep their messages."""
        conversation = [
            {"role": "system", "content": "Be brief."}, {"role": "user", "content": "Read a.txt, see " + URL},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "1", "content": "file text"}]
        for body in (request(), request(messages=conversation, tools=[TOOL], stream=True, temperature=0.2, max_tokens=50)):
            allowed, clean = run(body)
            self.assertTrue(allowed, clean)
            self.assertEqual(json.loads(clean)["messages"], body["messages"])

    # Each trick is a separate way the provider could fetch an address, so each one has its own refusal.
    def test_ways_to_make_the_provider_fetch_an_address(self) -> None:
        """Proves every trick that could make the provider fetch an address is refused."""
        self.refused("unknown_field", request(mcp_servers=[{"type": "url", "url": URL}]))
        self.refused("unknown_field", request(web_search_options={}))
        self.refused("bad_tool", request(tools=[{"type": "web_search", "function": {"name": "x"}}]))
        self.refused("missing_field", request(tools=[{"type": "web_fetch_20250910", "name": "web_fetch"}]))
        picture = [{"type": "image_url", "image_url": {"url": URL}}]
        self.refused("bad_text", request(messages=[{"role": "user", "content": picture}]))
        for key in ("$ref", "$schema", "$id", "id"):
            sneaky = json.loads(json.dumps(TOOL))
            sneaky["function"]["parameters"][key] = URL
            self.refused("outside_reference", request(tools=[sneaky]))

    def test_unknown_fields_at_every_level(self) -> None:
        """Proves an unknown field is refused at the top level, in a message and in a tool."""
        self.refused("unknown_field", request(new_feature=True))
        self.refused("unknown_field", request(messages=[{"role": "user", "content": "x", "url": URL}]))
        self.refused("unknown_field", request(tools=[{**TOOL, "server": URL}]))
        for extra in ({"server": URL}, {"properties": {"path": {"fetch": URL}}}, {"items": {"anyOf": [{"fetch": URL}]}}):
            self.refused("unknown_field", request(tools=[{"type": "function", "function": {"name": "x", "parameters": extra}}]))

    def test_schema_word_values_and_serialized_size_are_checked(self) -> None:
        """Proves schema fields hold the right kind of value, and the clean copy can't be too big."""
        for bad_schema in ({"enum": "a"}, {"type": "bogus"}, {"required": [1]}, {"uniqueItems": "yes"}):
            self.refused("wrong_type", request(tools=[{"type": "function", "function": {"name": "x", "parameters": bad_schema}}]))
        self.refused("bad_number", request(tools=[{"type": "function", "function": {"name": "x", "parameters": {"minLength": -1}}}]))
        self.refused("bad_text", request(tools=[{"type": "function", "function": {"name": "bad name", "parameters": {}}}]))
        # 4-byte UTF-8 characters stay under MAX_BYTES in UTF-8 but expand 3x when ASCII-escaped by json.dumps.
        raw = json.dumps(request(messages=[{"role": "user", "content": "\U0001f600" * 30000}]), ensure_ascii=False).encode("utf-8")
        self.assertLess(len(raw), rc.MAX_BYTES)
        self.refused("too_big", raw)

    def test_an_object_may_be_a_default(self) -> None:
        """Proves a tool may use an object as a default, but not one with a link in it."""
        for word, value, reason in (("default", {}, None), ("default", {"a": [{"b": 1}]}, None), ("enum", [{"a": 1}], None),
                                    ("default", {"$ref": URL}, "outside_reference"), ("const", {"a": [{"$ref": URL}]}, "outside_reference"),
                                    ("enum", [{"$id": URL}], "outside_reference")):
            with self.subTest(word=word, value=value):
                body = request(tools=[{"type": "function", "function": {"name": "x", "parameters": {"properties": {"o": {word: value}}}}}])
                if reason:
                    self.refused(reason, body)
                else:
                    self.assertTrue(rc.check("POST", rc.PATH, "application/json", json.dumps(body).encode())[0])

    def test_custom_allowed_models(self) -> None:
        """Proves callers can specify allowed model names explicitly."""
        body = json.dumps(request(model="qwen4")).encode()
        self.assertEqual(rc.check("POST", rc.PATH, "application/json", body)[0], False)
        self.assertEqual(rc.check("POST", rc.PATH, "application/json", body, models={"qwen4"})[0], True)

    def test_a_tool_may_name_its_inputs_anything(self) -> None:
        """Proves an input called 'id' or 'url' passes, because it is a name and not a schema field."""
        inputs = {"type": "object", "additionalProperties": False, "$defs": {"a": {"type": "string"}},
                  "properties": {"id": {"$ref": "#/$defs/a"}, "url": {"type": "array", "items": {"type": "string"}}}}
        allowed, why = run(request(tools=[{"type": "function", "function": {"name": "x", "parameters": inputs}}]))
        self.assertTrue(allowed, why)

    def test_empty_content_is_refused(self) -> None:
        """Proves only an assistant message with tool calls may leave its text out."""
        for message in ({"role": "user"}, {"role": "system"}, {"role": "tool", "tool_call_id": "1"}):
            self.refused("bad_text", request(messages=[{**message, "content": None}]))
        self.refused("missing_field", request(messages=[{"role": "assistant", "content": None}]))

    def test_tricks_with_field_names(self) -> None:
        """Proves a field name with changed capitals, and a repeated field name, are refused."""
        self.refused("unknown_field", request(Messages=[]))
        self.refused("repeated_field", b'{"model":"other","model":"tiny","messages":[{"role":"user","content":"x"}]}')
        self.refused("repeated_field", b'{"model":"tiny","messages":[{"role":"user","content":"x","content":"y"}]}')

    def test_wrong_address_model_or_format(self) -> None:
        """Proves the wrong address, method, content type, model or message role is refused."""
        self.refused("wrong_address", request(), path="/v1/models")
        self.refused("wrong_address", request(), path=rc.PATH + "?q=" + SECRET)
        self.refused("wrong_address", request(), method="GET")
        self.refused("wrong_content_type", request(), kind="text/plain")
        self.assertTrue(run(request(), kind="application/json;charset=UTF-8")[0])
        self.refused("wrong_model", request(model="other"))
        self.refused("wrong_model", request(model=["tiny"]))
        self.refused("bad_role", request(messages=[{"role": "developer", "content": "x"}]))

    # Each line sends one bad request and checks its exact reason.
    def test_broken_or_huge_requests(self) -> None:
        """Proves broken JSON, NaN, oversized bodies, deep nesting and bad numbers are refused."""
        self.refused("invalid_json", b"not json")
        self.refused("invalid_json", b"\xff\xfe")
        self.refused("wrong_type", b"[]")
        self.refused("invalid_number", b'{"model":"tiny","messages":[],"temperature":NaN}')
        self.refused("too_big", b" " * (rc.MAX_BYTES + 1))
        self.refused("bad_number", request(max_tokens=True))
        self.refused("bad_number", request(max_tokens=rc.MAX_TOKENS + 1))
        self.assertFalse(run(b"[" * 200000)[0])

    # Hermes always sends this one. It only sets how long the model thinks, so four fixed words are allowed.
    def test_thinking_time_is_one_of_four_words(self) -> None:
        """Proves reasoning_effort takes four fixed words, and streaming options stay refused."""
        for effort in ("none", "low", "medium", "high"):
            self.assertTrue(run(request(reasoning_effort=effort))[0], effort)
        for effort in ("max", "None", "", None, 1, ["none"], {"effort": "low"}):
            self.refused("bad_effort", request(reasoning_effort=effort))
        self.refused("unknown_field", request(stream=True, stream_options={"include_usage": True}))

    def test_a_fault_in_the_checker_refuses(self) -> None:
        """Proves that an error inside the checker refuses the request, and never passes it."""
        with mock.patch.object(rc, "message", side_effect=RuntimeError(SECRET)):
            self.refused("checker_error", request())


    def test_only_fixed_headers_are_sent(self) -> None:
        """Proves the headers to send are a short fixed list, with no key and no provider feature switches."""
        self.assertEqual(set(rc.SEND_HEADERS), {"Content-Type", "Accept"})

    # Times are plain numbers here, so the test doesn't wait.
    def test_limits_on_requests_and_tokens(self) -> None:
        """Proves the minute, day and token limits each refuse, a refusal isn't counted, and time frees them again."""
        small, large = (run(request(max_tokens=size))[1] for size in (1, rc.MAX_TOKENS))
        allowance = rc.Allowance()
        for _ in range(rc.PER_MINUTE):
            self.assertEqual(allowance.take(small, 0), (True, ""))
        self.assertEqual(allowance.take(small, 59), (False, "too_many_this_minute"))
        self.assertEqual(allowance.take(small, 61), (True, ""))
        day = rc.Allowance()
        self.assertTrue(all(day.take(small, 10 * n)[0] for n in range(rc.PER_DAY)))
        self.assertEqual(day.take(small, 10 * rc.PER_DAY), (False, "too_many_today"))
        self.assertTrue(day.take(small, 86400)[0])
        tokens = rc.Allowance()
        self.assertTrue(all(tokens.take(large, 10 * n)[0] for n in range(rc.TOKENS_PER_DAY // rc.MAX_TOKENS)))
        self.assertEqual(tokens.take(large, 5000), (False, "too_many_tokens_today"))
        self.assertEqual(tokens.take(b"junk", 5000), (False, "checker_error"))

    # A request with a huge question and a one-word answer used to count as one token.
    def test_text_sent_is_limited_too(self) -> None:
        """Proves large requests that ask for tiny replies run out of allowance."""
        large = run(request(messages=[{"role": "user", "content": "x" * 200_000}], max_tokens=1))[1]
        allowance, sent = rc.Allowance(), 0
        while allowance.take(large, 10 * sent)[0]:
            sent += 1
        self.assertEqual(sent, rc.BYTES_PER_DAY // len(large))
        self.assertEqual(allowance.take(large, 10 * sent), (False, "too_much_text_today"))

    # Verifies DEFAULT_LIMITS vs LOCAL_LIMITS, fail-closed limits_for(), and that agent requests cannot change limits.
    def test_local_limits_and_fail_closed_selection(self) -> None:
        """Proves local-model limits expand daily quotas while keeping minute burst, and unclear kinds fail closed."""
        self.assertEqual(rc.DEFAULT_LIMITS, (20, 500, 400_000, 8_000_000))
        self.assertEqual(rc.LOCAL_LIMITS, (20, 2_000, 8_200_000, 100_000_000))
        self.assertEqual(rc.limits_for("local"), rc.LOCAL_LIMITS)
        for unclear in ("remote", None, "", "LOCAL", " local", "unknown", True):
            self.assertEqual(rc.limits_for(unclear), rc.DEFAULT_LIMITS)  # type: ignore[arg-type]
        for bad_limits in ((20, 500, 400_000), (20, 500, 0, 8_000_000), (True, 500, 400_000, 8_000_000)):
            with self.assertRaises(ValueError):
                rc.Allowance(limits=bad_limits)  # type: ignore[arg-type]
        small = run(request(max_tokens=1))[1]
        local_day = rc.Allowance(limits=rc.limits_for("local"))
        for idx in range(rc.LOCAL_PER_DAY):
            self.assertEqual(local_day.take(small, 10 * idx), (True, ""))
        self.assertEqual(local_day.take(small, 10 * rc.LOCAL_PER_DAY), (False, "too_many_today"))
        local_min = rc.Allowance(limits=rc.LOCAL_LIMITS)
        for _ in range(rc.LOCAL_PER_MINUTE):
            self.assertEqual(local_min.take(small, 0), (True, ""))
        self.assertEqual(local_min.take(small, 59), (False, "too_many_this_minute"))
        local_tok = rc.Allowance(limits=rc.LOCAL_LIMITS)
        big_tok = json.dumps({"max_tokens": 1_000_000}).encode()
        for idx in range(8):
            self.assertEqual(local_tok.take(big_tok, 100 * idx), (True, ""))
        self.assertEqual(local_tok.take(json.dumps({"max_tokens": 200_000}).encode(), 900), (True, ""))
        self.assertEqual(local_tok.take(small, 950), (False, "too_many_tokens_today"))
        huge = run(request(messages=[{"role": "user", "content": "x" * 200_000}], max_tokens=1))[1]
        local_bytes, sent = rc.Allowance(limits=rc.LOCAL_LIMITS), 0
        while local_bytes.take(huge, 10 * sent)[0]:
            sent += 1
        self.assertEqual(sent, rc.LOCAL_BYTES_PER_DAY // len(huge))
        self.assertEqual(local_bytes.take(huge, 10 * sent), (False, "too_much_text_today"))
        for field in ("limits", "provider_kind", "local_model"):
            self.refused("unknown_field", request(**{field: "local"}))

    # The threads all start together, so without the lock more than the limit could get through.
    def test_requests_at_the_same_moment_share_one_limit(self) -> None:
        """Proves many requests at once never pass the limit for a minute."""
        small, allowance = run(request(max_tokens=1))[1], rc.Allowance()
        with ThreadPoolExecutor(16) as pool:
            answers = list(pool.map(lambda _: allowance.take(small, 0)[0], range(400)))
        self.assertEqual(sum(answers), rc.PER_MINUTE)


if __name__ == "__main__":
    unittest.main()
