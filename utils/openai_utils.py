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
import cv2  # type: ignore
import base64

from openai import OpenAI  # type: ignore
from dotenv import load_dotenv  # type: ignore

from utils.common_utils import get_image_mime_type

dot_file = os.path.join(os.path.dirname(__file__), "../.env")
load_dotenv(dot_file)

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
                openai_api_key = os.environ.get("OPENAI_API_KEY")
                if not openai_api_key:
                    raise ValueError("OPENAI_API_KEY must be set to use OpenAI models.")
                _openai_client = OpenAI(api_key=openai_api_key)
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
    raw_response = None
    parsed_response = None
    openai_client = get_openai_client()

    for attempt in range(max_retries):
        try:
            messages = []
            if system_prompt:
                role = "developer" if model_name.startswith(("o1", "o3")) else "system"
                messages.append({"role": role, "content": system_prompt})

            messages.append({"role": "user", "content": content})

            response = openai_client.chat.completions.create(
                model=model_name,
                messages=messages,
                **generation_configs,
            )
            raw_response = response.choices[0].message.content
            parsed_response = result_parsing_func(raw_response)

            if check_parsed_response_not_none:
                assert (
                    parsed_response is not None
                ), f"Parsed response is None, Here is the raw response:\n{raw_response}"

            return {
                "raw_response": raw_response,
                "parsed_response": parsed_response,
            }

        except Exception as e:
            print(
                f"Warning: OpenAI API call (model={model_name}) failed on attempt {attempt + 1} of {max_retries}. Error: {e}",
            )

            if attempt + 1 == max_retries:
                print(f"Error: All {max_retries} retry attempts failed.")
                raise e

            delay = base_interval_sec * (2 ** (attempt - 1)) if attempt > 0 else 0
            print(f"Retrying in {delay} seconds...")
            if delay > 0:
                time.sleep(delay)

    print("Error: Exited retry loop unexpectedly.")
    return {
        "raw_response": raw_response,
        "parsed_response": parsed_response,
    }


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
                nvidia_api_key = os.environ.get("NVIDIA_API_KEY")
                if not nvidia_api_key:
                    raise ValueError(
                        "NVIDIA_API_KEY must be set to use NVIDIA models."
                    )
                nvidia_api_key = nvidia_api_key.strip()
                nvidia_api_base = os.environ.get(
                    "NVIDIA_API_BASE", "https://integrate.api.nvidia.com/v1"
                )
                _nvidia_client = OpenAI(api_key=nvidia_api_key, base_url=nvidia_api_base)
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
    raw_response = None
    parsed_response = None
    nvidia_client = get_nvidia_client()

    # NVIDIA integrate API is chat/completions (text) only — it rejects
    # multimodal image_url parts with HTTP 400. Drop image parts so text
    # (e.g. figure description + caption) still goes through.
    text_only_content = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "image_url":
            continue
        text_only_content.append(part)
    content = text_only_content

    for attempt in range(max_retries):
        try:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": content})

            response = nvidia_client.chat.completions.create(
                model=model_name,
                messages=messages,
                **generation_configs,
            )
            raw_response = _extract_llm_content(response.choices[0].message)
            parsed_response = result_parsing_func(raw_response)

            if check_parsed_response_not_none:
                assert (
                    parsed_response is not None
                ), f"Parsed response is None, Here is the raw response:\n{raw_response}"

            return {
                "raw_response": raw_response,
                "parsed_response": parsed_response,
            }

        except Exception as e:
            print(
                f"Warning: NVIDIA API call (model={model_name}) failed on attempt {attempt + 1} of {max_retries}. Error: {e}",
            )

            if attempt + 1 == max_retries:
                print(f"Error: All {max_retries} retry attempts failed.")
                raise e

            delay = base_interval_sec * (2 ** (attempt - 1)) if attempt > 0 else 0
            print(f"Retrying in {delay} seconds...")
            if delay > 0:
                time.sleep(delay)

    print("Error: Exited retry loop unexpectedly.")
    return {
        "raw_response": raw_response,
        "parsed_response": parsed_response,
    }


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
                th_api_key = os.environ.get("TOKENHARBOUR_API_KEY")
                if not th_api_key:
                    raise ValueError(
                        "TOKENHARBOUR_API_KEY must be set to use Tokenharbour models."
                    )
                th_api_key = th_api_key.strip()
                th_api_base = os.environ.get(
                    "TOKENHARBOUR_API_BASE", "https://tokenharbor.ai/v1"
                )
                _tokenharbour_client = OpenAI(api_key=th_api_key, base_url=th_api_base)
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
    raw_response = None
    parsed_response = None
    th_client = get_tokenharbour_client()

    # Tokenharbour is chat/completions (text) only — drop image parts.
    text_only_content = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "image_url":
            continue
        text_only_content.append(part)
    content = text_only_content

    for attempt in range(max_retries):
        try:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": content})

            response = th_client.chat.completions.create(
                model=model_name,
                messages=messages,
                **generation_configs,
            )
            raw_response = response.choices[0].message.content
            parsed_response = result_parsing_func(raw_response)

            if check_parsed_response_not_none:
                assert (
                    parsed_response is not None
                ), f"Parsed response is None, Here is the raw response:\n{raw_response}"

            return {
                "raw_response": raw_response,
                "parsed_response": parsed_response,
            }

        except Exception as e:
            print(
                f"Warning: Tokenharbour API call (model={model_name}) failed on attempt {attempt + 1} of {max_retries}. Error: {e}",
            )

            if attempt + 1 == max_retries:
                print(f"Error: All {max_retries} retry attempts failed.")
                raise e

            delay = base_interval_sec * (2 ** (attempt - 1)) if attempt > 0 else 0
            print(f"Retrying in {delay} seconds...")
            if delay > 0:
                time.sleep(delay)

    print("Error: Exited retry loop unexpectedly.")
    return {
        "raw_response": raw_response,
        "parsed_response": parsed_response,
    }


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
