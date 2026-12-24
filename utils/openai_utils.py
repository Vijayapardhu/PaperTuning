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

from typing import Any
import re
import json
import time
import os
import sys
import threading
import random
import cv2  # type: ignore
import base64

from openai import OpenAI  # type: ignore

from utils.common_utils import get_image_mime_type
from utils.llm_env import (
    api_key,
    base_url,
    llm_api_key,
    llm_auth,
    llm_base_url,
    load_env_file,
)

dot_file = os.path.join(os.path.dirname(__file__), "../.env")
load_env_file(dot_file)

# Hard ceiling on a single OpenAI-compatible request. The SDK's own default is
# a 600s read timeout with internal retries, which makes a stalled endpoint look
# like a hung pipeline for many minutes. With an explicit timeout and the SDK's
# internal retries disabled, one attempt fails in bounded time and the retry
# loop in the call_* helpers moves on (or finally raises).
LLM_REQUEST_TIMEOUT_SECONDS = float(os.environ.get("PAPER_LLM_TIMEOUT_SECONDS", "300"))

# A streamed response gets a per-chunk read timeout, so an endpoint that drips
# one token every few seconds can hold a request open for hours (observed:
# 12,747s on a single attempt). This caps the whole stream wall-clock.
LLM_STREAM_MAX_SECONDS = float(os.environ.get("PAPER_LLM_STREAM_MAX_SECONDS", "900"))

_openai_client = None
_openai_client_lock = threading.Lock()


def get_openai_client() -> OpenAI:
    """Returns a shared OpenAI client, creating it on first use.

    The client is created lazily so that OPENAI_API_KEY is only required when
    an OpenAI model is actually called (e.g. Gemini-only setups don't need it).
    """
    global _openai_client
    if _openai_client is None:
        with _openai_client_lock:
            if _openai_client is None:
                openai_api_key = api_key("OPENAI_API_KEY")
                _openai_client = OpenAI(
                    api_key=openai_api_key,
                    timeout=LLM_REQUEST_TIMEOUT_SECONDS,
                    max_retries=0,
                )
    return _openai_client


def parse_openai_json_results(response: str):
    if not response or not isinstance(response, str):
        return None

    json_pattern = r"```json(.*?)```"
    matches = re.findall(json_pattern, response, re.DOTALL)

    if not matches:
        json_pattern = r"(\{.*\}|\[.*\])"
        matches = re.findall(json_pattern, response, re.DOTALL)

    for json_string in matches:
        json_string = json_string.strip()
        try:
            parsed_json = json.loads(json_string)
            return parsed_json
        except json.JSONDecodeError:
            try:
                json_string_clean = re.sub(r"[\x00-\x1F\x7F]", "", json_string)
                json_string_clean = re.sub(r",\s*([\]}])", r"\1", json_string_clean)
                json_string_clean = re.sub(
                    r'\\(?![\\"/bfnrtu])', r"\\\\", json_string_clean
                )

                parsed_json = json.loads(json_string_clean)
                return parsed_json
            except json.JSONDecodeError:
                continue

    try:
        start_idx = response.find("{")
        end_idx = response.rfind("}")
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            json_string = response[start_idx : end_idx + 1]
            json_string_clean = re.sub(r"[\x00-\x1F\x7F]", "", json_string)
            json_string_clean = re.sub(r",\s*([\]}])", r"\1", json_string_clean)
            json_string_clean = re.sub(
                r'\\(?![\\"/bfnrtu])', r"\\\\", json_string_clean
            )
            return json.loads(json_string_clean)
    except Exception:
        pass

    try:
        start_idx = response.find("[")
        end_idx = response.rfind("]")
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            json_string = response[start_idx : end_idx + 1]
            json_string_clean = re.sub(r"[\x00-\x1F\x7F]", "", json_string)
            json_string_clean = re.sub(r",\s*([\]}])", r"\1", json_string_clean)
            json_string_clean = re.sub(
                r'\\(?![\\"/bfnrtu])', r"\\\\", json_string_clean
            )
            return json.loads(json_string_clean)
    except Exception:
        pass

    return None  # No valid JSON found


# ---------------------------------------------------------------------------
# Rate-limit handling (shared by every OpenAI-compatible provider)
# ---------------------------------------------------------------------------
# Gateways such as NVIDIA answer 429 when the pipeline fans out section writers
# against one model. Two mitigations, both scoped to the model that actually
# rate-limited us:
#   1. exponential backoff with full jitter, so retries stop arriving in lockstep;
#   2. one in-flight request per model (a semaphore) once that model has 429'd.
_RATE_LIMIT_STATE_LOCK = threading.Lock()
_THROTTLED_MODELS: dict[str, threading.Semaphore] = {}


def throttle_for(model_name: str) -> threading.Semaphore | None:
    """The serializing semaphore for a model, or None when it is not throttled."""
    with _RATE_LIMIT_STATE_LOCK:
        return _THROTTLED_MODELS.get(model_name)


def mark_rate_limited(model_name: str) -> None:
    """Serialize future requests to a model that answered 429."""
    with _RATE_LIMIT_STATE_LOCK:
        _THROTTLED_MODELS.setdefault(model_name, threading.BoundedSemaphore(1))


def reset_rate_limit_state() -> None:
    """Forget which models are throttled (test hook)."""
    with _RATE_LIMIT_STATE_LOCK:
        _THROTTLED_MODELS.clear()


def is_rate_limit_error(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if status == 429:
        return True
    text = str(exc).lower()
    return "429" in text or "rate limit" in text or "too many requests" in text


def _retry_after_seconds(exc: Exception) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not headers:
        return None
    for key, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        raw = headers.get(key)
        if raw is None:
            continue
        try:
            return float(raw) * scale
        except (TypeError, ValueError):
            continue
    return None


def backoff_delay_seconds(attempt: int, base_interval_sec: int, exc: Exception) -> float:
    """Jittered exponential backoff, honoring Retry-After when the server sends it."""
    retry_after = _retry_after_seconds(exc)
    if retry_after is not None:
        return min(retry_after, 120.0) + random.uniform(0.0, 1.0)
    ceiling = min(float(base_interval_sec) * (2 ** max(attempt, 0)), 120.0)
    return random.uniform(0.0, ceiling)


def _openai_compatible_call(
    client: OpenAI,
    content: list[Any],
    model_name: str,
    label: str,
    drop_images: bool = False,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    system_prompt: str = None,
):
    """One retrying chat/completions call against any OpenAI-compatible client.

    Every provider shares this single implementation; they differ only in the
    client (base URL + key + auth header) and whether the endpoint accepts image
    parts in the request.
    """
    if drop_images:
        content = [
            part
            for part in content
            if not (isinstance(part, dict) and part.get("type") == "image_url")
        ]

    raw_response = None
    parsed_response = None
    call_start = time.time()

    for attempt in range(max_retries):
        attempt_start = time.time()
        try:
            messages = []
            if system_prompt:
                role = "developer" if model_name.startswith(("o1", "o3")) else "system"
                messages.append({"role": role, "content": system_prompt})

            messages.append({"role": "user", "content": content})

            throttle = throttle_for(model_name)
            if throttle is None:
                raw_response = create_chat_completion(
                    client, model_name, messages, generation_configs
                )
            else:
                with throttle:
                    raw_response = create_chat_completion(
                        client, model_name, messages, generation_configs
                    )
            parsed_response = result_parsing_func(raw_response)
            if check_parsed_response_not_none:
                assert (
                    parsed_response is not None
                ), f"Parsed response is None, Here is the raw response:\n{raw_response}"

            print(
                f"[TIMING] {label} model={model_name} attempt={attempt + 1} "
                f"elapsed={time.time() - attempt_start:.2f}s "
                f"total={time.time() - call_start:.2f}s status=ok"
            )
            return {
                "raw_response": raw_response,
                "parsed_response": parsed_response,
            }

        except Exception as e:
            rate_limited = is_rate_limit_error(e)
            print(
                f"Warning: {label} API call (model={model_name}) failed on attempt {attempt + 1} of {max_retries} "
                f"(elapsed={time.time() - attempt_start:.2f}s total={time.time() - call_start:.2f}s). Error: {e}",
            )

            if rate_limited:
                mark_rate_limited(model_name)
                print(
                    f"Warning: {label} model={model_name} is rate-limited; "
                    f"requests to this model are now serialized (1 in flight)."
                )

            if attempt + 1 == max_retries:
                print(f"Error: All {max_retries} retry attempts failed.")
                raise e

            if rate_limited:
                delay = backoff_delay_seconds(attempt, base_interval_sec, e)
            else:
                delay = min(base_interval_sec * (2 ** attempt), 60.0) * random.uniform(0.5, 1.5)
            print(f"Retrying in {delay:.1f} seconds...")
            if delay > 0:
                time.sleep(delay)

    print("Error: Exited retry loop unexpectedly.")
    return {
        "raw_response": raw_response,
        "parsed_response": parsed_response,
    }


def call_compatible_models_with_content(
    client: OpenAI,
    content: list[Any],
    model_name: str,
    label: str = "LLM",
    drop_images: bool = False,
    **kwargs,
):
    """Call any OpenAI-compatible endpoint with OpenAI-style content parts."""
    return _openai_compatible_call(
        client, content, model_name, label, drop_images=drop_images, **kwargs
    )


def call_openai_models_with_content(
    content: list[Any],
    model_name: str,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    system_prompt: str = None,
):
    return _openai_compatible_call(
        get_openai_client(),
        content,
        model_name,
        "OpenAI",
        drop_images=False,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        system_prompt=system_prompt,
    )


def call_openai_models_with_text_prompt(
    prompt: str,
    model_name: str,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    system_prompt: str = None,
):
    return call_openai_models_with_content(
        content=[{"type": "text", "text": prompt}],
        model_name=model_name,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        system_prompt=system_prompt,
    )


def get_openai_image_part_from_path(image_path: str):
    with open(image_path, "rb") as image_file:
        base64_image = base64.b64encode(image_file.read()).decode("utf-8")

    mime_type = get_image_mime_type(image_path, default="image/jpeg")
    image_content = [
        {
            "type": "image_url",
            "image_url": {
                "url": f"data:{mime_type};base64,{base64_image}",
            },
        }
    ]
    return image_content


# ---------------------------------------------------------------------------
# NVIDIA (build.nvidia.com / integrate.api.nvidia.com) OpenAI-compatible backend
# ---------------------------------------------------------------------------

_nvidia_client = None
_nvidia_client_lock = threading.Lock()


def get_nvidia_client() -> OpenAI:
    """Returns a shared OpenAI client pointed at the NVIDIA API.

    OpenCode serves NVIDIA models through the NVIDIA integrate API
    (https://integrate.api.nvidia.com/v1), which is OpenAI-compatible.
    This mirrors that path so paper-orchestra can use any NVIDIA model
    (e.g. nvidia/nemotron-3-ultra-550b-a55b) with the stored NVIDIA key.

    Set NVIDIA_API_KEY (and optionally NVIDIA_API_BASE) in the environment or
    .env file. NVIDIA_API_BASE defaults to https://integrate.api.nvidia.com/v1.
    """
    global _nvidia_client
    if _nvidia_client is None:
        with _nvidia_client_lock:
            if _nvidia_client is None:
                nvidia_api_key = api_key("NVIDIA_API_KEY").strip()
                nvidia_api_base = base_url(
                    "NVIDIA_API_BASE", "https://integrate.api.nvidia.com/v1"
                )
                _nvidia_client = OpenAI(
                    api_key=nvidia_api_key,
                    base_url=nvidia_api_base,
                    timeout=LLM_REQUEST_TIMEOUT_SECONDS,
                    max_retries=0,
                )
    return _nvidia_client


def _extract_llm_content(message) -> str:
    """Best-effort extraction of assistant text.

    Some NVIDIA models (e.g. nemotron) emit their answer in
    `reasoning_content` with `content` left None, so fall back to that.
    """
    content = getattr(message, "content", None)
    if content:
        return content
    reasoning = getattr(message, "reasoning_content", None)
    if reasoning:
        return reasoning
    return ""


def _delta_text(delta, field: str) -> str:
    value = getattr(delta, field, None)
    if value:
        return value
    extra = getattr(delta, "model_extra", None) or {}
    return extra.get(field) or ""


def create_chat_completion(
    client, model_name: str, messages: list, generation_configs: dict
) -> str:
    """One chat/completions call, transparently handling stream=True.

    Both modes return the final assistant text (falling back to
    `reasoning_content` for reasoning models). Streaming keeps bytes flowing so
    the call is observable and the read timeout applies per chunk, instead of
    waiting for a single buffered response.
    """
    configs = dict(generation_configs or {})
    # `system_instruction` is a Gemini field; OpenAI-compatible endpoints reject
    # it (the SDK raises "unexpected keyword argument"). Translate it into a
    # system message unless the caller already supplied one, and drop the other
    # Gemini-only keys the OpenAI client cannot accept.
    system_instruction = configs.pop("system_instruction", None)
    if system_instruction and not any(
        isinstance(m, dict) and m.get("role") == "system" for m in messages
    ):
        messages = [{"role": "system", "content": system_instruction}] + list(messages)
    for gemini_only in (
        "response_mime_type",
        "response_schema",
        "safety_settings",
        "candidate_count",
        "max_output_tokens",
    ):
        configs.pop(gemini_only, None)

    if not configs.get("stream"):
        response = client.chat.completions.create(
            model=model_name, messages=messages, **configs
        )
        choices = getattr(response, "choices", None)
        if not choices or choices[0] is None:
            raise ValueError(
                f"Empty choices from model={model_name} "
                f"(finish_reason={getattr(response, 'finish_reason', None)})"
            )
        text = _extract_llm_content(getattr(choices[0], "message", None))
        if not text:
            raise ValueError(
                f"Empty completion from model={model_name} "
                f"(finish_reason={getattr(choices[0], 'finish_reason', None)})"
            )
        return text

    content_parts: list = []
    reasoning_parts: list = []
    finish_reason = None
    stream_start = time.time()
    for chunk in client.chat.completions.create(
        model=model_name, messages=messages, **configs
    ):
        elapsed = time.time() - stream_start
        if elapsed > LLM_STREAM_MAX_SECONDS:
            raise TimeoutError(
                f"model={model_name} stream ran {elapsed:.0f}s without finishing "
                f"(cap {LLM_STREAM_MAX_SECONDS:.0f}s, "
                f"{len(''.join(content_parts))} chars received)"
            )
        choices = getattr(chunk, "choices", None)
        if not choices:
            continue
        choice = choices[0]
        # Some gateways send keepalive chunks with a null choice/delta.
        if choice is None:
            continue
        finish_reason = getattr(choice, "finish_reason", None) or finish_reason
        delta = getattr(choice, "delta", None)
        if delta is None:
            continue
        text = _delta_text(delta, "content")
        if text:
            content_parts.append(text)
        reasoning = _delta_text(delta, "reasoning_content")
        if reasoning:
            reasoning_parts.append(reasoning)

    if finish_reason == "length":
        raise ValueError(
            f"model={model_name} hit the token limit (finish_reason=length): "
            f"the output is truncated after {len(''.join(content_parts))} chars"
        )
    if finish_reason is None:
        print(
            f"Warning: model={model_name} stream ended without a finish_reason; "
            "the structural validators decide whether the output is complete."
        )
    result = "".join(content_parts) or "".join(reasoning_parts)
    if not result:
        raise ValueError(
            f"Empty completion from model={model_name}: the stream carried no "
            "content and no reasoning_content"
        )
    return result


def call_nvidia_models_with_content(
    content: list[Any],
    model_name: str,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    system_prompt: str = None,
):
    # The NVIDIA integrate API is chat/completions (text) only — it rejects
    # multimodal image_url parts with HTTP 400, so image parts are dropped.
    return _openai_compatible_call(
        get_nvidia_client(),
        content,
        model_name,
        "NVIDIA",
        drop_images=True,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        system_prompt=system_prompt,
    )


def call_nvidia_models_with_text_prompt(
    prompt: str,
    model_name: str,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    system_prompt: str = None,
):
    return call_nvidia_models_with_content(
        content=[{"type": "text", "text": prompt}],
        model_name=model_name,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        system_prompt=system_prompt,
    )


# ---------------------------------------------------------------------------
# Tokenharbour (DeepSeek) OpenAI-compatible backend
# ---------------------------------------------------------------------------
_tokenharbour_client = None
_tokenharbour_client_lock = threading.Lock()


def get_tokenharbour_client() -> OpenAI:
    """Returns a shared OpenAI client pointed at the Tokenharbour API.

    Tokenharbour serves DeepSeek models through an OpenAI-compatible endpoint
    (https://tokenharbor.ai/v1), so paper-orchestra can use models like
    deepseek-v4.1-flash with the stored TOKENHARBOUR_API_KEY.

    Set TOKENHARBOUR_API_KEY (and optionally TOKENHARBOUR_API_BASE) in the
    environment or .env file. TOKENHARBOUR_API_BASE defaults to
    https://tokenharbor.ai/v1.
    """
    global _tokenharbour_client
    if _tokenharbour_client is None:
        with _tokenharbour_client_lock:
            if _tokenharbour_client is None:
                th_api_key = api_key("TOKENHARBOUR_API_KEY").strip()
                th_api_base = base_url(
                    "TOKENHARBOUR_API_BASE", "https://tokenharbor.ai/v1"
                )
                _tokenharbour_client = OpenAI(
                    api_key=th_api_key,
                    base_url=th_api_base,
                    timeout=LLM_REQUEST_TIMEOUT_SECONDS,
                    max_retries=0,
                )
    return _tokenharbour_client


def call_tokenharbour_models_with_content(
    content: list[Any],
    model_name: str,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    system_prompt: str = None,
):
    # Tokenharbour is chat/completions (text) only — image parts are dropped.
    return _openai_compatible_call(
        get_tokenharbour_client(),
        content,
        model_name,
        "Tokenharbour",
        drop_images=True,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        system_prompt=system_prompt,
    )


def call_tokenharbour_models_with_text_prompt(
    prompt: str,
    model_name: str,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    system_prompt: str = None,
):
    return call_tokenharbour_models_with_content(
        content=[{"type": "text", "text": prompt}],
        model_name=model_name,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        system_prompt=system_prompt,
    )


# ---------------------------------------------------------------------------
# Provider-driven client: ONE OpenAI-compatible client for whichever provider
# the orchestrator selected for the run (base URL + key + auth header).
# ---------------------------------------------------------------------------


def normalize_llm_base_url(url: str) -> str:
    """Return the OpenAI-compatible base URL for `url`.

    Google exposes its OpenAI-compatible chat API under `/openai` while the
    provider catalog stores the native base (`…/v1beta`); anything else is used
    unchanged.
    """
    clean = (url or "").rstrip("/")
    if "generativelanguage.googleapis.com" in clean and not clean.endswith("/openai"):
        return clean + "/openai"
    return clean


def _auth_headers(auth: str, key: str) -> dict:
    """Extra auth header the endpoint expects (the SDK already sends Bearer)."""
    if auth == "x-api-key":
        return {"x-api-key": key}
    if auth == "x-goog-api-key":
        return {"x-goog-api-key": key}
    return {}


_llm_client = None
_llm_client_lock = threading.Lock()


def get_llm_client() -> OpenAI:
    """OpenAI-compatible client for the run's chosen provider.

    Base URL, key and auth style come from the orchestrator (PAPER_LLM_*), so
    every provider that speaks the OpenAI chat/completions schema works without
    the pipeline having to recognise the vendor.
    """
    global _llm_client
    if _llm_client is None:
        with _llm_client_lock:
            if _llm_client is None:
                base = llm_base_url()
                if not base:
                    raise RuntimeError(
                        "No provider base URL configured (PAPER_LLM_BASE_URL is unset)"
                    )
                key = llm_api_key()
                headers = _auth_headers(llm_auth(), key)
                _llm_client = OpenAI(
                    api_key=key,
                    base_url=normalize_llm_base_url(base),
                    timeout=LLM_REQUEST_TIMEOUT_SECONDS,
                    max_retries=0,
                    default_headers=headers or None,
                )
    return _llm_client


def call_generic_models_with_content(
    content: list[Any],
    model_name: str,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    system_prompt: str = None,
):
    """Call the run's provider through the generic OpenAI-compatible client."""
    return _openai_compatible_call(
        get_llm_client(),
        content,
        model_name,
        "LLM",
        drop_images=False,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        system_prompt=system_prompt,
    )


def call_generic_models_with_text_prompt(
    prompt: str,
    model_name: str,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    system_prompt: str = None,
):
    return call_generic_models_with_content(
        content=[{"type": "text", "text": prompt}],
        model_name=model_name,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        system_prompt=system_prompt,
    )
