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

import re
import json
from typing import Dict, Any

from google import genai
from google.genai import types  # type: ignore
import time
import os
import mimetypes
import base64
import threading

import dotenv

from utils.common_utils import get_image_mime_type
from utils.llm_env import api_key, llm_base_url, load_env_file, saas_mode
from utils.openai_utils import (
    call_compatible_models_with_content,
    call_generic_models_with_text_prompt,
    call_nvidia_models_with_content,
    call_nvidia_models_with_text_prompt,
    get_llm_client,
    get_nvidia_client,
    parse_openai_json_results,
)

dot_file = os.path.join(os.path.dirname(__file__), "../.env")
load_env_file(dot_file)

_genai_client = None
_genai_client_lock = threading.Lock()


def get_genai_client() -> genai.Client:
    """Returns a shared Gemini client, creating it on first use.

    The client is created lazily so that Gemini credentials are only required
    when a Gemini model is actually called (e.g. OpenAI-only setups don't need
    them). Vertex AI takes precedence over GEMINI_API_KEY when both are set.
    """
    global _genai_client
    if _genai_client is None:
        with _genai_client_lock:
            if _genai_client is None:
                vertex_ai_project = os.getenv("VERTEX_AI_PROJECT")
                vertex_ai_location = os.getenv("VERTEX_AI_LOCATION")
                gemini_api_key = (
                    api_key("GEMINI_API_KEY") if saas_mode() else os.getenv("GEMINI_API_KEY")
                )

                if vertex_ai_project and vertex_ai_location:
                    print(
                        f"Using Vertex AI configuration. Project: {vertex_ai_project}, Location: {vertex_ai_location}"
                    )
                    _genai_client = genai.Client(
                        vertexai=True,
                        project=vertex_ai_project,
                        location=vertex_ai_location,
                    )
                elif gemini_api_key:
                    print("Using Gemini API Key configuration.")
                    _genai_client = genai.Client(api_key=gemini_api_key)
                else:
                    raise ValueError(
                        "Either VERTEX_AI_PROJECT/VERTEX_AI_LOCATION or GEMINI_API_KEY"
                        " must be set to use Gemini models."
                    )
    return _genai_client


def parse_gemini_json_results(response: str):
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

    return None  # No valid JSON found


def parse_gemini_latex_results(response: str):
    match = re.search(r"```latex\s*(.*?)\s*```", response.strip(), re.DOTALL)
    if match:
        latex_string = match.group(1)
    else:
        latex_string = response.strip()
        # A truncated response loses the closing fence, so the regex above
        # misses; drop a leading ```latex / ``` fence line and any trailing
        # fence so the saved .tex stays compilable downstream.
        if latex_string.startswith("```"):
            nl = latex_string.find("\n")
            latex_string = latex_string[nl + 1:] if nl != -1 else ""
        stripped = latex_string.rstrip()
        if stripped.endswith("```"):
            latex_string = stripped[:-3].rstrip()
    return latex_string


def parse_gemini_json_latex_response(response_text: str) -> Dict[str, Any]:
    """
    Extracts the JSON worklog and the LaTeX code from the LLM response.
    Expected format:
      ... arbitrary text ...
      ```json
      { ... }
      ```
      ... arbitrary text ...
      ```latex
      ...
      ```
    """
    result = {"json": None, "latex": None}

    json_match = re.search(r"```json\s*(.*?)\s*```", response_text, re.DOTALL)
    if json_match:
        try:
            result["json"] = json.loads(json_match.group(1))
        except json.JSONDecodeError:
            print(" >> Error: Failed to parse JSON worklog from response.")
            result["json"] = {"error": "Invalid JSON format returned"}

    latex_match = re.search(r"```latex\s*(.*?)\s*```", response_text, re.DOTALL)
    if latex_match:
        result["latex"] = latex_match.group(1)
    else:
        print(" >> Warning: No ```latex``` block found.")

    return json.dumps(result)


def call_gemini_with_contents(
    contents: types.Content,
    model_name: str,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: callable = parse_gemini_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
):
    """
    Calls the Gemini API (text-only) with retry logic and exponential backoff.
    """
    # Provider-driven routing: the run has one OpenAI-compatible endpoint.
    if llm_base_url():
        return _call_compatible_with_contents(
            contents,
            model_name,
            get_llm_client(),
            "LLM",
            max_retries=max_retries,
            base_interval_sec=base_interval_sec,
            result_parsing_func=result_parsing_func,
            generation_configs=generation_configs,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )

    # NVIDIA models (standalone mode) use the OpenAI-compatible client.
    if "nvidia" in model_name.lower() or "nemotron" in model_name.lower():
        return _call_compatible_with_contents(
            contents,
            model_name,
            get_nvidia_client(),
            "NVIDIA",
            drop_images=True,
            max_retries=max_retries,
            base_interval_sec=base_interval_sec,
            result_parsing_func=result_parsing_func,
            generation_configs=generation_configs,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )

    raw_response = None
    parsed_response = None

    genai_client = get_genai_client()
    for attempt in range(max_retries):
        try:
            response = genai_client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(**generation_configs),
            )

            if not response or not hasattr(response, "text") or response.text is None:
                raise ValueError("Incomplete response from Gemini API or empty text")

            raw_response = response.text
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
            error_msg = str(e)
            print(
                f"Warning: Gemini API call failed on attempt {attempt + 1} of {max_retries}. Error: {error_msg}",
            )

            if (
                "maximum number of tokens allowed" in error_msg.lower()
                or "400 bad request" in error_msg.lower()
                or "code: 400" in error_msg.lower()
                or "400 invalid_argument" in error_msg.lower()
            ):
                print("Detected input token count exceed. Not retrying.")
                raise e

            if attempt + 1 == max_retries:
                print(f"Error: All {max_retries} retry attempts failed.")
                raise e

            delay = base_interval_sec * (2 ** (attempt - 1)) if attempt > 0 else 0
            print(f"Retrying in {delay} seconds...")
            if delay > 0:
                time.sleep(delay)

    print("Error: Exited retry loop unexpectedly.")
    return {"raw_response": raw_response, "parsed_response": parsed_response}


def _call_compatible_with_contents(
    contents: types.Content,
    model_name: str,
    client,
    label: str,
    drop_images: bool = False,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: callable = parse_openai_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
):
    """
    Route a Gemini-style `contents` (list of types.Part) to any OpenAI-compatible
    endpoint. Text parts are sent as text, image inline_data as image_url data
    URIs, and PDF inline_data is extracted to text via pypdf.
    """
    import io

    import pypdf

    content_parts = []
    for part in contents:
        text = getattr(part, "text", None)
        if text:
            content_parts.append({"type": "text", "text": text})
            continue
        inline = getattr(part, "inline_data", None)
        if inline is not None:
            mime = (getattr(inline, "mime_type", "") or "")
            data = getattr(inline, "data", None)
            if data and "pdf" in mime.lower():
                try:
                    reader = pypdf.PdfReader(io.BytesIO(data))
                    extracted = "\n".join(
                        (page.extract_text() or "") for page in reader.pages
                    )
                    content_parts.append(
                        {"type": "text", "text": "PDF Content:\n" + extracted}
                    )
                except Exception:
                    content_parts.append(
                        {"type": "text", "text": "[PDF content could not be extracted]"}
                    )
            elif data and mime.startswith("image/"):
                b64 = base64.b64encode(data).decode("utf-8")
                content_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    }
                )
            elif data:
                content_parts.append({"type": "text", "text": f"[attachment: {mime}]"})

    cfg = dict(generation_configs) if generation_configs else {}
    system_prompt = None
    if "system_instruction" in cfg:
        system_prompt = cfg.pop("system_instruction")
    if "temperature" in cfg:
        cfg.pop("temperature")

    return call_compatible_models_with_content(
        client,
        content_parts,
        model_name,
        label,
        drop_images=drop_images,
        generation_configs=cfg,
        result_parsing_func=result_parsing_func,
        check_parsed_response_not_none=check_parsed_response_not_none,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
        system_prompt=system_prompt,
    )


def call_gemini_with_text_prompt(
    prompt: str,
    model_name: str,
    result_parsing_func: callable = parse_gemini_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    max_retries: int = 5,
    base_interval_sec: int = 5,
):
    # Provider-driven routing (see call_gemini_with_contents).
    if llm_base_url():
        cfg = dict(generation_configs) if generation_configs else {}
        system_prompt = None
        if "system_instruction" in cfg:
            system_prompt = cfg.pop("system_instruction")
        if "temperature" in cfg:
            cfg.pop("temperature")
        return call_generic_models_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            result_parsing_func=result_parsing_func,
            generation_configs=cfg,
            check_parsed_response_not_none=check_parsed_response_not_none,
            max_retries=max_retries,
            base_interval_sec=base_interval_sec,
            system_prompt=system_prompt,
        )

    # NVIDIA models (via OpenCode's NVIDIA API) use the OpenAI-compatible client.
    if "nvidia" in model_name.lower() or "nemotron" in model_name.lower():
        cfg = dict(generation_configs) if generation_configs else {}
        system_prompt = None
        if "system_instruction" in cfg:
            system_prompt = cfg.pop("system_instruction")
        if "temperature" in cfg:
            cfg.pop("temperature")
        return call_nvidia_models_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            result_parsing_func=result_parsing_func,
            generation_configs=cfg,
            check_parsed_response_not_none=check_parsed_response_not_none,
            max_retries=max_retries,
            base_interval_sec=base_interval_sec,
            system_prompt=system_prompt,
        )

    contents = [types.Part(text=prompt)]
    return call_gemini_with_contents(
        contents=contents,
        model_name=model_name,
        result_parsing_func=result_parsing_func,
        generation_configs=generation_configs,
        check_parsed_response_not_none=check_parsed_response_not_none,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
    )


def call_gemini_with_images(
    prompt: str,
    images: list[str],
    model_name: str,
    result_parsing_func: callable = parse_gemini_json_results,
    generation_configs: dict = {},
    check_parsed_response_not_none: bool = True,
    max_retries: int = 5,
    base_interval_sec: int = 5,
):
    llm_contents = [
        types.Part.from_text(text=prompt),
    ]
    for image_path in images:
        with open(image_path, "rb") as f:
            img_bytes = f.read()
        llm_contents.append(
            types.Part.from_bytes(
                data=img_bytes,
                mime_type=get_image_mime_type(image_path, default="image/png"),
            )
        )

    response_dict = call_gemini_with_contents(
        contents=llm_contents,
        model_name=model_name,
        generation_configs=generation_configs,
        result_parsing_func=result_parsing_func,
        check_parsed_response_not_none=check_parsed_response_not_none,
        max_retries=max_retries,
        base_interval_sec=base_interval_sec,
    )
    return response_dict


def generate_image_with_gemini(
    model_name: str,
    prompt: str,
    aspect_ratio: str = "16:9",
    generation_configs: dict = None,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    save_path: str = None,
) -> str:
    """
    Directly calls Gemini for image generation and returns base64.
    """
    if generation_configs is None:
        generation_configs = {}

    genai_client = get_genai_client()
    for attempt in range(max_retries):
        try:
            config_args = {
                "temperature": 0.7,
                "candidate_count": 1,
                "response_modalities": ["IMAGE"],
                "image_config": types.ImageConfig(
                    aspect_ratio=aspect_ratio, image_size="1k"
                ),
            }
            config_args.update(generation_configs)

            response = genai_client.models.generate_content(
                model=model_name,
                contents=[types.Part.from_text(text=prompt)],
                config=types.GenerateContentConfig(**config_args),
            )
            if hasattr(response, "candidates") and response.candidates:
                if (
                    len(response.candidates) > 0
                    and response.candidates[0].content
                    and response.candidates[0].content.parts
                ):
                    for part in response.candidates[0].content.parts:
                        if part.inline_data:
                            img_base64 = base64.b64encode(part.inline_data.data).decode(
                                "utf-8"
                            )

                            if save_path:
                                try:
                                    os.makedirs(
                                        os.path.dirname(save_path), exist_ok=True
                                    )
                                    with open(save_path, "wb") as fh:
                                        fh.write(base64.b64decode(img_base64))
                                    print(
                                        f"Image for prompt '{prompt}' saved to {save_path}"
                                    )
                                except Exception as e:
                                    print(
                                        f"Warning: Failed to save image to {save_path}: {e}"
                                    )

                            return img_base64
        except Exception as e:
            print(f"Warning: Gemini API image generation failed {e}.")
            if attempt + 1 == max_retries:
                print(
                    f"Error: All {max_retries} retry attempts failed for image generation."
                )
                break

            delay = base_interval_sec * (2 ** (attempt - 1)) if attempt > 0 else 0
            print(f"Retrying in {delay} seconds...")
            if delay > 0:
                time.sleep(delay)

    return None
