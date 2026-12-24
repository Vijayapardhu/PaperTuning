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

import json
import os
from typing import Optional, Callable, Dict, Any

from google.genai import types

from utils.gemini_utils import (
    call_gemini_with_text_prompt,
    parse_gemini_json_results,
    call_gemini_with_contents,
    call_gemini_with_images,
)
from utils.openai_utils import (
    call_openai_models_with_text_prompt,
    call_openai_models_with_content,
    call_generic_models_with_text_prompt,
    call_generic_models_with_content,
    parse_openai_json_results,
    get_openai_image_part_from_path,
    call_nvidia_models_with_text_prompt,
    call_nvidia_models_with_content,
    call_tokenharbour_models_with_text_prompt,
    call_tokenharbour_models_with_content,
)
from utils.llm_env import llm_base_url
from utils.pdf_utils import load_paper


def identity_parse(response: str):
    return response


def get_llm_parser(model_name: str, return_json: bool = True) -> Callable:
    if not return_json:
        return identity_parse

    if (
        "gpt" in model_name.lower()
        or "o1" in model_name.lower()
        or "o3" in model_name.lower()
        or "nvidia" in model_name.lower()
        or "nemotron" in model_name.lower()
        or "deepseek" in model_name.lower()
    ):
        return parse_openai_json_results
    else:
        return parse_gemini_json_results


def call_llm_with_text_prompt(
    prompt: str,
    model_name: str,
    generation_configs: Optional[Dict[str, Any]] = None,
    check_parsed_response_not_none: bool = True,
    return_json: bool = True,
    result_parsing_func: Optional[Callable] = None,
    system_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Unified function to call either Gemini or OpenAI models based on the model_name.
    """
    parser = (
        result_parsing_func
        if result_parsing_func is not None
        else get_llm_parser(model_name, return_json)
    )

    if generation_configs is None:
        generation_configs = {}

    if llm_base_url():
        # Provider-driven routing: the orchestrator supplied one OpenAI-compatible
        # endpoint, so the model name must not select the client *or* the parser
        # (an OpenAI-shaped reply needs an OpenAI-shaped parser).
        generic_parser = (
            result_parsing_func
            if result_parsing_func is not None
            else (parse_openai_json_results if return_json else identity_parse)
        )
        configs = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs:
            system_prompt = configs.pop("system_instruction")
        return call_generic_models_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            generation_configs=configs,
            result_parsing_func=generic_parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )

    if (
        "gpt" in model_name.lower()
        or "o1" in model_name.lower()
        or "o3" in model_name.lower()
    ):
        configs_for_openai = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs_for_openai:
            system_prompt = configs_for_openai.pop("system_instruction")
        if "temperature" in configs_for_openai:
            configs_for_openai.pop("temperature")

        response_dict = call_openai_models_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            generation_configs=configs_for_openai,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
        return response_dict
    elif (
        "nvidia" in model_name.lower() or "nemotron" in model_name.lower()
    ):
        configs_for_nvidia = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs_for_nvidia:
            system_prompt = configs_for_nvidia.pop("system_instruction")
        if "temperature" in configs_for_nvidia:
            configs_for_nvidia.pop("temperature")

        response_dict = call_nvidia_models_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            generation_configs=configs_for_nvidia,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
        return response_dict
    elif "deepseek" in model_name.lower() or "muse" in model_name.lower() or "mimo" in model_name.lower():
        configs_for_th = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs_for_th:
            system_prompt = configs_for_th.pop("system_instruction")
        if "temperature" in configs_for_th:
            configs_for_th.pop("temperature")

        response_dict = call_tokenharbour_models_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            generation_configs=configs_for_th,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
        return response_dict
    else:
        response_dict = call_gemini_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )
        return response_dict


def call_llm_with_images(
    prompt: str,
    images: list[str],
    model_name: str,
    generation_configs: Optional[Dict[str, Any]] = None,
    check_parsed_response_not_none: bool = True,
    return_json: bool = True,
    result_parsing_func: Optional[Callable] = None,
    system_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Unified function to call either Gemini or OpenAI models with images based on the model_name.
    """
    parser = (
        result_parsing_func
        if result_parsing_func is not None
        else get_llm_parser(model_name, return_json)
    )

    if generation_configs is None:
        generation_configs = {}

    if llm_base_url():
        # Provider-driven routing (see call_llm_with_text_prompt).
        generic_parser = (
            result_parsing_func
            if result_parsing_func is not None
            else (parse_openai_json_results if return_json else identity_parse)
        )
        configs = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs:
            system_prompt = configs.pop("system_instruction")

        content = [{"type": "text", "text": prompt}]
        for image_path in images:
            content.extend(get_openai_image_part_from_path(image_path))

        return call_generic_models_with_content(
            content=content,
            model_name=model_name,
            generation_configs=configs,
            result_parsing_func=generic_parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )

    if (
        "gpt" in model_name.lower()
        or "o1" in model_name.lower()
        or "o3" in model_name.lower()
    ):
        # Copy to avoid side-effects on caller's dictionary
        configs_for_openai = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs_for_openai:
            system_prompt = configs_for_openai.pop("system_instruction")
        if "temperature" in configs_for_openai:
            configs_for_openai.pop("temperature")

        content = [{"type": "text", "text": prompt}]
        for image_path in images:
            content.extend(get_openai_image_part_from_path(image_path))

        response_dict = call_openai_models_with_content(
            content=content,
            model_name=model_name,
            generation_configs=configs_for_openai,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
        return response_dict
    elif (
        "nvidia" in model_name.lower() or "nemotron" in model_name.lower()
    ):
        configs_for_nvidia = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs_for_nvidia:
            system_prompt = configs_for_nvidia.pop("system_instruction")
        if "temperature" in configs_for_nvidia:
            configs_for_nvidia.pop("temperature")

        content = [{"type": "text", "text": prompt}]
        for image_path in images:
            content.extend(get_openai_image_part_from_path(image_path))

        response_dict = call_nvidia_models_with_content(
            content=content,
            model_name=model_name,
            generation_configs=configs_for_nvidia,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
        return response_dict
    elif "deepseek" in model_name.lower() or "muse" in model_name.lower() or "mimo" in model_name.lower():
        configs_for_th = dict(generation_configs) if generation_configs else {}
        if system_prompt is None and "system_instruction" in configs_for_th:
            system_prompt = configs_for_th.pop("system_instruction")
        if "temperature" in configs_for_th:
            configs_for_th.pop("temperature")

        content = [{"type": "text", "text": prompt}]
        for image_path in images:
            content.extend(get_openai_image_part_from_path(image_path))

        response_dict = call_tokenharbour_models_with_content(
            content=content,
            model_name=model_name,
            generation_configs=configs_for_th,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
        return response_dict
    else:
        response_dict = call_gemini_with_images(
            prompt=prompt,
            images=images,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )
        return response_dict


def call_llm_with_pdf(
    pdf_path: str,
    prompt: str,
    model_name: str,
    system_instruction: Optional[str] = None,
    temperature: float = 0.7,
    check_parsed_response_not_none: bool = True,
    return_json: bool = True,
    result_parsing_func: Optional[Callable] = None,
) -> Dict[str, Any]:
    """
    Unified function to evaluate a PDF.
    Passes raw PDF bytes to Gemini, and extracted text to OpenAI.
    """
    parser = (
        result_parsing_func
        if result_parsing_func is not None
        else get_llm_parser(model_name, return_json)
    )

    if llm_base_url():
        # Provider-driven routing: send the PDF's text, not raw bytes.
        generic_parser = (
            result_parsing_func
            if result_parsing_func is not None
            else (parse_openai_json_results if return_json else identity_parse)
        )
        paper_text = load_paper(pdf_path, min_size=100)
        full_prompt = f"Paper Content:\n{paper_text}\n\nTask:\n{prompt}"
        configs = {"temperature": temperature}
        if system_instruction is not None:
            configs["system_instruction"] = system_instruction
        return call_generic_models_with_text_prompt(
            prompt=full_prompt,
            model_name=model_name,
            generation_configs=configs,
            result_parsing_func=generic_parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )

    if (
        "gpt" in model_name.lower()
        or "o1" in model_name.lower()
        or "o3" in model_name.lower()
    ):
        paper_text = load_paper(pdf_path, min_size=100)
        full_prompt = f"Paper Content:\n{paper_text}\n\nTask:\n{prompt}"

        generation_configs = {}
        response_dict = call_openai_models_with_text_prompt(
            prompt=full_prompt,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_instruction,
        )
        return response_dict
    elif (
        "nvidia" in model_name.lower() or "nemotron" in model_name.lower()
    ):
        paper_text = load_paper(pdf_path, min_size=100)
        full_prompt = f"Paper Content:\n{paper_text}\n\nTask:\n{prompt}"

        generation_configs = {"temperature": temperature}
        if system_instruction is not None:
            generation_configs["system_instruction"] = system_instruction

        response_dict = call_nvidia_models_with_text_prompt(
            prompt=full_prompt,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )
        return response_dict
    elif "deepseek" in model_name.lower() or "muse" in model_name.lower() or "mimo" in model_name.lower():
        paper_text = load_paper(pdf_path, min_size=100)
        full_prompt = f"Paper Content:\n{paper_text}\n\nTask:\n{prompt}"

        generation_configs = {"temperature": temperature}
        if system_instruction is not None:
            generation_configs["system_instruction"] = system_instruction

        response_dict = call_tokenharbour_models_with_text_prompt(
            prompt=full_prompt,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )
        return response_dict
    else:
        with open(pdf_path, "rb") as f:
            pdf_bytes = f.read()

        contents = [
            types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            types.Part.from_text(text=prompt),
        ]

        generation_configs = {"temperature": temperature}
        if system_instruction is not None:
            generation_configs["system_instruction"] = system_instruction

        response_dict = call_gemini_with_contents(
            contents=contents,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )
        return response_dict


def call_llm_with_contents(
    contents: list[Any],
    model_name: str,
    generation_configs: Optional[Dict[str, Any]] = None,
    check_parsed_response_not_none: bool = True,
    return_json: bool = True,
    result_parsing_func: Optional[Callable] = None,
    system_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Unified function to call either Gemini, OpenAI, or NVIDIA models with a
    structured content list (text + image parts).

    `contents` elements are OpenAI-style content parts, e.g.
    {"type": "text", "text": "..."} or
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}.
    """
    parser = (
        result_parsing_func
        if result_parsing_func is not None
        else get_llm_parser(model_name, return_json)
    )

    if generation_configs is None:
        generation_configs = {}

    # Normalize `contents`: bare strings -> {"type": "text", "text": str}
    # so NVIDIA/OpenAI (OpenAI-format content) and Gemini both accept it.
    # Also convert google.genai.types.Part objects (used by paper_banana_utils)
    # to plain dicts; drop image parts since NVIDIA/deepseek are text-only.
    normalized_contents = []
    for part in contents:
        if isinstance(part, str):
            normalized_contents.append({"type": "text", "text": part})
        elif isinstance(part, dict):
            normalized_contents.append(part)
        else:
            # google.genai.types.Part object
            text = getattr(part, "text", None)
            if text:
                normalized_contents.append({"type": "text", "text": text})
            # image parts are dropped (NVIDIA/deepseek are text-only)
    contents = normalized_contents

    if (
        "gpt" in model_name.lower()
        or "o1" in model_name.lower()
        or "o3" in model_name.lower()
    ):
        if "system_instruction" in generation_configs:
            system_prompt = generation_configs.pop("system_instruction")
        if "temperature" in generation_configs:
            generation_configs.pop("temperature")

        return call_openai_models_with_content(
            content=contents,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
    elif (
        "nvidia" in model_name.lower() or "nemotron" in model_name.lower()
    ):
        if "system_instruction" in generation_configs:
            system_prompt = generation_configs.pop("system_instruction")
        if "temperature" in generation_configs:
            generation_configs.pop("temperature")

        return call_nvidia_models_with_content(
            content=contents,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
    elif "deepseek" in model_name.lower() or "muse" in model_name.lower() or "mimo" in model_name.lower():
        if "system_instruction" in generation_configs:
            system_prompt = generation_configs.pop("system_instruction")
        if "temperature" in generation_configs:
            generation_configs.pop("temperature")

        return call_tokenharbour_models_with_content(
            content=contents,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
            system_prompt=system_prompt,
        )
    else:
        # Gemini path: flatten text parts and join images.
        text_parts = []
        image_paths = []
        for part in contents:
            if isinstance(part, dict) and part.get("type") == "text":
                text_parts.append(part.get("text", ""))
            elif isinstance(part, dict) and part.get("type") == "image_url":
                url = part.get("image_url", {}).get("url", "")
                if url.startswith("data:"):
                    # data URI: decode and write to a temp file for Gemini
                    import base64
                    import tempfile
                    import os

                    header, b64 = url.split(",", 1)
                    ext = "png"
                    if "image/jpeg" in header:
                        ext = "jpg"
                    fd, tmp_path = tempfile.mkstemp(suffix="." + ext)
                    with os.fdopen(fd, "wb") as f:
                        f.write(base64.b64decode(b64))
                    image_paths.append(tmp_path)
                else:
                    image_paths.append(url)
            else:
                text_parts.append(str(part))

        prompt = "\n".join(t for t in text_parts if t)
        return call_gemini_with_images(
            prompt=prompt,
            images=image_paths,
            model_name=model_name,
            generation_configs=generation_configs,
            result_parsing_func=parser,
            check_parsed_response_not_none=check_parsed_response_not_none,
        )
