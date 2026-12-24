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

"""Provider-routing tests (plain asserts, no framework).

Run:  python tests/test_provider_routing.py

Proves a managed (SaaS) run routes every provider through ONE OpenAI-compatible
client chosen by the provider — not by the model name — while standalone runs
keep the legacy model-name routing.
"""

import base64
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import utils.gemini_utils as gu  # noqa: E402
import utils.llm_backend_utils as lb  # noqa: E402
import utils.openai_utils as ou  # noqa: E402

_PNG_1PX = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8AgAAAG/wF/"
    "1B0WAAAAAElFTkSuQmCC"
)


def _saas(base="https://api.example.test/v1", auth="bearer", key="sk-test"):
    os.environ["PAPER_SAAS_MODE"] = "1"
    os.environ["PAPER_LLM_BASE_URL"] = base
    os.environ["PAPER_LLM_API_KEY"] = key
    os.environ["PAPER_LLM_AUTH"] = auth
    os.environ["PAPER_LLM_MODEL"] = "m"
    ou._llm_client = None  # the client is cached per process


def _standalone():
    for name in (
        "PAPER_SAAS_MODE",
        "PAPER_LLM_BASE_URL",
        "PAPER_LLM_API_KEY",
        "PAPER_LLM_AUTH",
        "PAPER_LLM_MODEL",
    ):
        os.environ.pop(name, None)
    ou._llm_client = None


def test_normalize_and_auth_headers():
    assert ou.normalize_llm_base_url(
        "https://generativelanguage.googleapis.com/v1beta"
    ) == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert ou.normalize_llm_base_url(
        "https://generativelanguage.googleapis.com/v1beta/openai"
    ) == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert ou.normalize_llm_base_url("https://api.openai.com/v1/") == "https://api.openai.com/v1"
    assert ou._auth_headers("bearer", "k") == {}
    assert ou._auth_headers("x-api-key", "k") == {"x-api-key": "k"}
    assert ou._auth_headers("x-goog-api-key", "k") == {"x-goog-api-key": "k"}
    print("TEST 1 PASS: base-URL normalization + auth headers")


def test_generic_client_config():
    _saas(
        base="https://generativelanguage.googleapis.com/v1beta",
        auth="x-goog-api-key",
        key="gk",
    )
    client = ou.get_llm_client()
    assert str(client.base_url).rstrip("/").endswith("/v1beta/openai"), client.base_url
    assert client.timeout == ou.LLM_REQUEST_TIMEOUT_SECONDS
    assert client.max_retries == 0
    assert client.default_headers.get("x-goog-api-key") == "gk"
    print("TEST 2 PASS: generic client uses the provider's base URL + auth + timeout")


def test_dispatcher_routes_by_provider():
    _saas()
    calls = {}
    original = lb.call_generic_models_with_text_prompt
    lb.call_generic_models_with_text_prompt = lambda **kw: (calls.update(kw) or {"ok": 1})
    try:
        # A model name that used to fall through to the Gemini path.
        lb.call_llm_with_text_prompt(prompt="p", model_name="claude-sonnet-4.6")
    finally:
        lb.call_generic_models_with_text_prompt = original
    assert calls["model_name"] == "claude-sonnet-4.6"
    assert calls["result_parsing_func"] is ou.parse_openai_json_results, "parser must follow the client"
    print("TEST 3 PASS: managed run routes by provider; OpenAI-shaped parser")


def test_dispatcher_legacy_when_standalone():
    _standalone()
    calls = {}
    original = lb.call_openai_models_with_text_prompt
    lb.call_openai_models_with_text_prompt = lambda **kw: (calls.update(kw) or {})
    try:
        lb.call_llm_with_text_prompt(prompt="p", model_name="gpt-4o-mini")
    finally:
        lb.call_openai_models_with_text_prompt = original
    assert calls["model_name"] == "gpt-4o-mini"
    print("TEST 4 PASS: standalone keeps the legacy model-name routing")


def test_gemini_utils_generic_in_managed_run():
    _saas()
    calls = {}
    original = gu.call_generic_models_with_text_prompt
    gu.call_generic_models_with_text_prompt = lambda **kw: (calls.update(kw) or {})
    try:
        gu.call_gemini_with_text_prompt(
            prompt="p",
            model_name="claude-sonnet-4.6",
            generation_configs={"system_instruction": "SYS"},
        )
    finally:
        gu.call_generic_models_with_text_prompt = original
    assert calls["system_prompt"] == "SYS"
    assert "system_instruction" not in calls["generation_configs"]
    print("TEST 5 PASS: gemini_utils uses the generic client in a managed run")


def test_images_generic_keeps_image_parts():
    _saas()
    with tempfile.TemporaryDirectory() as d:
        img = os.path.join(d, "x.png")
        with open(img, "wb") as f:
            f.write(base64.b64decode(_PNG_1PX))
        calls = {}
        original = lb.call_generic_models_with_content
        lb.call_generic_models_with_content = lambda **kw: (calls.update(kw) or {})
        try:
            lb.call_llm_with_images(prompt="p", images=[img], model_name="claude-sonnet-4.6")
        finally:
            lb.call_generic_models_with_content = original
    kinds = [part.get("type") for part in calls["content"]]
    assert "text" in kinds and "image_url" in kinds, kinds
    print("TEST 6 PASS: generic image path keeps image parts")


def main():
    test_normalize_and_auth_headers()
    test_generic_client_config()
    test_dispatcher_routes_by_provider()
    test_dispatcher_legacy_when_standalone()
    test_gemini_utils_generic_in_managed_run()
    test_images_generic_keeps_image_parts()
    _standalone()
    print("\nALL 6 PROVIDER-ROUTING TESTS PASSED")


if __name__ == "__main__":
    main()
