# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""LLM-call behaviour tests (plain asserts, no framework).

Run:  python tests/test_llm_calls.py

Covers the fix for the stalled section-writing request:
  * every OpenAI-compatible client has a bounded request timeout and no hidden
    SDK-internal retries;
  * create_chat_completion accumulates a streamed response and still handles
    non-streamed and reasoning-only responses;
  * the section-writing agent caps reference abstracts and asks for a bounded,
    streamed completion.
"""

import json
import os
import sys
import tempfile
import threading
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import utils.openai_utils as ou  # noqa: E402
import methods.agents.section_writing_agent as swa  # noqa: E402


class _Completions:
    def __init__(self, result):
        self.result = result
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.result


def _client(result):
    return SimpleNamespace(chat=SimpleNamespace(completions=_Completions(result)))


def _chunk(**delta):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(**delta))])


# ---------------------------------------------------------------------------
# Test 1: bounded timeout, no SDK-internal retries
# ---------------------------------------------------------------------------
def test_clients_have_bounded_timeout():
    os.environ.pop("PAPER_SAAS_MODE", None)
    os.environ["OPENAI_API_KEY"] = "sk-test-openai"
    os.environ["NVIDIA_API_KEY"] = "nvapi-test"
    os.environ["TOKENHARBOUR_API_KEY"] = "th-test"
    for factory in (
        ou.get_openai_client,
        ou.get_nvidia_client,
        ou.get_tokenharbour_client,
    ):
        client = factory()
        timeout = client.timeout
        read_timeout = getattr(timeout, "read", timeout)  # float or Timeout(...)
        assert read_timeout == ou.LLM_REQUEST_TIMEOUT_SECONDS, (
            factory.__name__,
            timeout,
        )
        assert client.max_retries == 0, factory.__name__
    print(
        f"TEST 1 PASS: clients timeout after {ou.LLM_REQUEST_TIMEOUT_SECONDS}s, "
        "max_retries=0"
    )


# ---------------------------------------------------------------------------
# Test 2: a streamed response is concatenated
# ---------------------------------------------------------------------------
def test_streaming_accumulates_content():
    client = _client(iter([_chunk(content="Hello"), _chunk(content=" world")]))
    text = ou.create_chat_completion(
        client, "m", [{"role": "user", "content": "x"}], {"stream": True}
    )
    assert text == "Hello world", text
    assert client.chat.completions.kwargs["stream"] is True
    print("TEST 2 PASS: streamed chunks are concatenated")


# ---------------------------------------------------------------------------
# Test 3: a non-streamed response is returned unchanged
# ---------------------------------------------------------------------------
def test_non_stream_message():
    result = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="plain"))]
    )
    client = _client(result)
    text = ou.create_chat_completion(client, "m", [], {})
    assert text == "plain", text
    assert "stream" not in client.chat.completions.kwargs
    print("TEST 3 PASS: non-streamed response returned as-is")


# ---------------------------------------------------------------------------
# Test 4: reasoning-only stream falls back to reasoning_content
# ---------------------------------------------------------------------------
def test_stream_reasoning_fallback():
    client = _client(
        iter([_chunk(reasoning_content="think1"), _chunk(reasoning_content="think2")])
    )
    text = ou.create_chat_completion(client, "m", [], {"stream": True})
    assert text == "think1think2", text
    print("TEST 4 PASS: reasoning-only stream falls back to reasoning_content")


# ---------------------------------------------------------------------------
# Test 5: section writing caps abstracts and streams a bounded completion
# ---------------------------------------------------------------------------
def test_section_writing_caps_abstracts_and_streams():
    with tempfile.TemporaryDirectory() as d:
        paths = {
            "outline_path": ("outline.json", "{}"),
            "template_path": ("template.tex", "T"),
            "idea_path": ("idea.md", "I"),
            "experimental_log_path": ("log.md", "L"),
            "guidelines_path": ("guidelines.md", "G"),
        }
        kwargs = {}
        for key, (name, text) in paths.items():
            p = os.path.join(d, name)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            kwargs[key] = p

        cmap = os.path.join(d, "citation_map.json")
        with open(cmap, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "refA": {
                        "title": "T1",
                        "authors": ["A", "B", "C", "D"],
                        "year": 2024,
                        "abstract": "A" * 2000,
                    },
                    "refB": {"title": "T2", "abstract": "short"},
                },
                f,
            )

        agent = swa.SectionWritingAgent(
            citation_map_path=cmap,
            figures_info_path=os.path.join(d, "nope", "info.json"),
            model_name="nvidia/nemotron-3-ultra-550b-a55b",
            **kwargs,
        )

        with open(cmap, encoding="utf-8") as f:
            lib = agent._format_citation_library(json.load(f))
        assert "A" * 2000 not in lib, "full abstract was not truncated"
        assert "A" * swa.MAX_CITATION_ABSTRACT_CHARS in lib
        assert len(lib) < 1200, len(lib)

        captured = {}

        complete = (
            "\\documentclass{article}\\begin{document}ok\\end{document}"
        )

        def fake_call(**call_kwargs):
            captured.update(call_kwargs)
            return {"parsed_response": complete, "raw_response": complete}

        original = swa.call_llm_with_images
        swa.call_llm_with_images = fake_call
        try:
            out_path = os.path.join(d, "out.tex")
            agent.run(output_path=out_path)
        finally:
            swa.call_llm_with_images = original

        gc = captured["generation_configs"]
        assert gc["stream"] is True, gc
        assert gc["max_tokens"] == swa.SECTION_WRITING_MAX_TOKENS, gc
        assert gc["system_instruction"]
        with open(out_path, encoding="utf-8") as f:
            assert f.read() == complete
    print(
        f"TEST 5 PASS: abstracts capped at {swa.MAX_CITATION_ABSTRACT_CHARS} chars; "
        f"stream=True, max_tokens={swa.SECTION_WRITING_MAX_TOKENS}"
    )


def test_create_chat_completion_translates_gemini_keys():
    result = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))]
    )
    client = _client(result)
    text = ou.create_chat_completion(
        client,
        "nvidia/nemotron-3-ultra-550b-a55b",
        [{"role": "user", "content": "hi"}],
        {
            "system_instruction": "SYS",
            "candidate_count": 1,
            "max_output_tokens": 5,
            "response_mime_type": "application/json",
            "temperature": 0.7,
        },
    )
    assert text == "ok"
    kwargs = client.chat.completions.kwargs
    assert kwargs["messages"][0] == {"role": "system", "content": "SYS"}
    assert kwargs["messages"][1] == {"role": "user", "content": "hi"}
    for key in (
        "system_instruction",
        "candidate_count",
        "max_output_tokens",
        "response_mime_type",
    ):
        assert key not in kwargs, (key, kwargs)
    assert kwargs["temperature"] == 0.7
    print("TEST 6 PASS: system_instruction -> system message; Gemini-only keys dropped")


def test_gemini_text_prompt_nvidia_strips_system_instruction():
    import utils.gemini_utils as gu

    captured = {}

    def fake(prompt, model_name, result_parsing_func=None, generation_configs=None,
             check_parsed_response_not_none=True, max_retries=5, base_interval_sec=5,
             system_prompt=None):
        captured["generation_configs"] = generation_configs
        captured["system_prompt"] = system_prompt
        return {"parsed_response": "{}", "raw_response": "{}"}

    original = gu.call_nvidia_models_with_text_prompt
    gu.call_nvidia_models_with_text_prompt = fake
    try:
        gu.call_gemini_with_text_prompt(
            prompt="p",
            model_name="nvidia/nemotron-3-ultra-550b-a55b",
            generation_configs={"temperature": 0.7, "system_instruction": "SYS"},
        )
    finally:
        gu.call_nvidia_models_with_text_prompt = original

    assert captured["system_prompt"] == "SYS", captured
    assert "system_instruction" not in captured["generation_configs"], captured
    assert "temperature" not in captured["generation_configs"], captured
    print(
        "TEST 7 PASS: gemini text-prompt nvidia branch strips "
        "system_instruction/temperature (was: TypeError)"
    )


def test_empty_stream_raises():
    """An endpoint that yields no content must fail, not return ""."""
    client = _client(iter([]))
    try:
        ou.create_chat_completion(client, "m", [], {"stream": True})
    except ValueError as e:
        assert "Empty completion" in str(e), str(e)
    else:
        raise AssertionError("an empty stream was accepted as a completion")
    print("TEST 8 PASS: empty stream raises instead of returning ''")


def test_truncated_stream_raises():
    """finish_reason=length is a truncated answer, not a finished one."""
    chunks = [
        _chunk(content="half a doc"),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content=None), finish_reason="length"
                )
            ]
        ),
    ]
    client = _client(iter(chunks))
    try:
        ou.create_chat_completion(client, "m", [], {"stream": True})
    except ValueError as e:
        assert "token limit" in str(e), str(e)
    else:
        raise AssertionError("a length-truncated stream was accepted")
    print("TEST 9 PASS: finish_reason=length raises a typed error")


def test_null_choice_chunk_is_skipped():
    """Keepalive chunks carry a null choice; they must not crash the stream."""
    chunks = [
        SimpleNamespace(choices=None),
        SimpleNamespace(choices=[None]),
        _chunk(content="ok"),
    ]
    client = _client(iter(chunks))
    text = ou.create_chat_completion(client, "m", [], {"stream": True})
    assert text == "ok", text
    print("TEST 10 PASS: null/empty keepalive chunks skipped")


class _RateLimited(Exception):
    status_code = 429

    def __init__(self, headers=None):
        super().__init__("Error code: 429 - rate limit exceeded")
        self.response = SimpleNamespace(status_code=429, headers=headers or {})


def test_rate_limit_backoff_is_jittered_and_honors_retry_after():
    """Retries must not arrive in lockstep; Retry-After wins when present."""
    delays = [ou.backoff_delay_seconds(0, 5, _RateLimited()) for _ in range(20)]
    assert all(0.0 <= d <= 5.0 for d in delays), delays
    assert len(set(round(d, 6) for d in delays)) > 1, f"no jitter: {delays}"

    honored = ou.backoff_delay_seconds(3, 5, _RateLimited(headers={"retry-after": "7"}))
    assert 7.0 <= honored <= 8.0, honored
    capped = ou.backoff_delay_seconds(10, 5, _RateLimited())
    assert capped <= 120.0, capped
    assert ou.is_rate_limit_error(_RateLimited()) is True
    print("TEST 11 PASS: 429 backoff jittered in [0,5]s, Retry-After honored, "
          "ceiling 120s")


def test_rate_limited_model_is_serialized():
    """After a 429, requests to that model run one at a time."""
    ou.reset_rate_limit_state()
    in_flight = {"now": 0, "max": 0}
    guard = threading.Lock()
    real_sleep = ou.time.sleep

    def fake_completion(client, model, messages, configs):
        with guard:
            in_flight["now"] += 1
            in_flight["max"] = max(in_flight["max"], in_flight["now"])
        real_sleep(0.05)
        with guard:
            in_flight["now"] -= 1
        return "response text"

    original = ou.create_chat_completion
    ou.create_chat_completion = fake_completion
    ou.time.sleep = lambda seconds: None
    try:
        def worker():
            ou._openai_compatible_call(
                client=None,
                content=[{"type": "text", "text": "hi"}],
                model_name="nvidia/nemotron-3-ultra-550b-a55b",
                label="NVIDIA",
                result_parsing_func=lambda raw: {"ok": True},
            )

        # Before any 429 the model is free to run concurrently.
        threads = [threading.Thread(target=worker) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert in_flight["max"] > 1, f"expected concurrency before 429, got {in_flight}"
        before_max = in_flight["max"]

        # A 429 engages the throttle for this model only.
        ou.mark_rate_limited("nvidia/nemotron-3-ultra-550b-a55b")
        in_flight["max"] = 0
        threads = [threading.Thread(target=worker) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert in_flight["max"] == 1, f"throttle did not serialize: {in_flight}"
        assert ou.throttle_for("gpt-5.6-sol") is None, "throttle leaked to another model"
    finally:
        ou.create_chat_completion = original
        ou.time.sleep = real_sleep
        ou.reset_rate_limit_state()
    print("TEST 12 PASS: 429 marks the model throttled; concurrency %d -> %d"
          % (before_max, in_flight["max"]))


def test_429_marks_model_and_retries():
    """A 429 response throttles the model and the retry succeeds."""
    ou.reset_rate_limit_state()
    attempts = {"n": 0}

    def flaky(client, model, messages, configs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise _RateLimited()
        return "ok text"

    original = ou.create_chat_completion
    real_sleep = ou.time.sleep
    ou.create_chat_completion = flaky
    ou.time.sleep = lambda seconds: None
    try:
        out = ou._openai_compatible_call(
            client=None,
            content=[{"type": "text", "text": "hi"}],
            model_name="nvidia/nemotron-3-ultra-550b-a55b",
            label="NVIDIA",
            max_retries=2,
            result_parsing_func=lambda raw: {"ok": True},
        )
        assert out["parsed_response"] == {"ok": True}, out
        assert attempts["n"] == 2, attempts
        assert ou.throttle_for("nvidia/nemotron-3-ultra-550b-a55b") is not None
    finally:
        ou.create_chat_completion = original
        ou.time.sleep = real_sleep
        ou.reset_rate_limit_state()
    print("TEST 13 PASS: 429 retried once, model throttled after the first failure")


def main():
    test_clients_have_bounded_timeout()
    test_streaming_accumulates_content()
    test_non_stream_message()
    test_stream_reasoning_fallback()
    test_section_writing_caps_abstracts_and_streams()
    test_create_chat_completion_translates_gemini_keys()
    test_gemini_text_prompt_nvidia_strips_system_instruction()
    test_empty_stream_raises()
    test_truncated_stream_raises()
    test_null_choice_chunk_is_skipped()
    test_rate_limit_backoff_is_jittered_and_honors_retry_after()
    test_rate_limited_model_is_serialized()
    test_429_marks_model_and_retries()
    print("\nALL 13 LLM-CALL TESTS PASSED")


if __name__ == "__main__":
    main()
