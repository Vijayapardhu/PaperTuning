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

"""Direct LLM image generation (Mistral image_generation connector).

Used only for diagrams that are NOT in the hardcoded code registry
(methods/diagram_generation.py): listed diagrams are rendered by
deterministic matplotlib code (exact text/numbers), while unlisted ones
fall back to a directly generated LLM image. Note the measured limitation:
LLM image models garble text and invent numbers, so this path suits
illustrative visuals without labels/data — never data charts.
"""

import json
import os
import os.path as osp
import re
import time

import requests
from dotenv import load_dotenv

_REPO_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
load_dotenv(osp.join(_REPO_ROOT, ".env"))


def _ext_for(data: bytes, fallback: str = "jpg") -> str:
    if data.startswith(b"\x89PNG"):
        return "png"
    if data.startswith(b"\xff\xd8"):
        return "jpg"
    if data.startswith(b"RIFF"):
        return "webp"
    return fallback


def _image_bytes_from_response(client, response) -> bytes:
    # Agent-based path: ToolFileChunk (file_id) -> files.download.
    for entry in response.outputs or []:
        content = getattr(entry, "content", None)
        if isinstance(content, str):
            continue
        for chunk in content or []:
            if getattr(chunk, "type", None) == "tool_file" and hasattr(chunk, "file_id"):
                resp = client.files.download(file_id=chunk.file_id)
                data = getattr(resp, "content", None)
                if isinstance(data, (bytes, bytearray)) and data:
                    return bytes(data)
                return resp.read()
    # Agentless path: signed URL in tool.execution info.result JSON,
    # also embedded as markdown in the assistant message.
    urls = []
    for entry in response.outputs or []:
        info = getattr(entry, "info", None) or {}
        result = info.get("result") if isinstance(info, dict) else None
        if isinstance(result, str):
            try:
                url = json.loads(result).get("url")
                if url:
                    urls.append(url)
            except (json.JSONDecodeError, AttributeError):
                pass
        content = getattr(entry, "content", None)
        if isinstance(content, str):
            urls += re.findall(r"!\[[^\]]*\]\((https?://[^)\s]+)\)", content)
    for url in dict.fromkeys(urls):
        return requests.get(url, timeout=120).content
    raise RuntimeError(f"no image in LLM response: {response.outputs!r}")


def generate_image_via_llm(prompt: str, out_path: str) -> str:
    """Generate one image directly with the Mistral image_generation tool.

    Saves to out_path (extension corrected to the actual image format) and
    returns the final path. Retries once or twice on 429 rate limits.
    Requires MISTRAL_API_KEY in the environment or repo-root .env.
    """
    api_key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "MISTRAL_API_KEY is not set (env or repo-root .env); "
            "LLM-direct image generation unavailable"
        )
    from mistralai.client import Mistral

    client = Mistral(api_key=api_key)
    response = None
    delay = 30
    for attempt in range(3):
        try:
            response = client.beta.conversations.start(
                model="mistral-medium-latest",
                instructions="Use the image generation tool when you have to create images.",
                tools=[{"type": "image_generation"}],
                inputs=prompt,
            )
            break
        except Exception as e:
            if "429" in str(e) and attempt < 2:
                print(f">> image_generation rate limited, retrying in {delay}s...")
                time.sleep(delay)
                delay *= 2
                continue
            raise

    data = _image_bytes_from_response(client, response)
    root, _ = osp.splitext(out_path)
    final_path = f"{root}.{_ext_for(data, osp.splitext(out_path)[1].lstrip('.') or 'jpg')}"
    os.makedirs(osp.dirname(os.path.abspath(final_path)), exist_ok=True)
    with open(final_path, "wb") as f:
        f.write(data)
    print(f"Saved LLM-generated image {final_path} ({len(data)} bytes)")
    return final_path
