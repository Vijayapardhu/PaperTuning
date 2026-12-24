"""Test Mistral image generation (Beta Agents + Conversations API).

Flow per https://docs.mistral.ai/studio/agents/agent-tools/image-generation :
1. Create an agent with tools=[{"type": "image_generation"}]
2. Start a conversation asking it to generate an image
3. Download each ToolFileChunk from the response via client.files.download

Usage:
    python test_mistral_image_generation.py ["<image prompt>"]

Requires MISTRAL_API_KEY in the environment or in .env. The key is never
printed. Set MISTRAL_IMAGE_AGENT_ID to reuse an existing agent instead of
creating a new one on every run.
"""

import json
import os
import re
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

from mistralai.client import Mistral

try:
    from mistralai.client.models import ToolFileChunk
except ImportError:  # mistralai v1 layout: mistralai.models
    from mistralai.models import ToolFileChunk  # type: ignore

DEFAULT_PROMPT = "Generate an orange cat in an office."
OUT_DIR = Path(__file__).parent / "mistral_image_output"


def is_tool_file(chunk) -> bool:
    return isinstance(chunk, ToolFileChunk) or (
        getattr(chunk, "type", None) == "tool_file" and hasattr(chunk, "file_id")
    )


def download_bytes(client, file_id: str) -> bytes:
    resp = client.files.download(file_id=file_id)
    content = getattr(resp, "content", None)
    if isinstance(content, (bytes, bytearray)) and content:
        return bytes(content)
    return resp.read()


def ext_for(data: bytes, fallback: str = "png") -> str:
    if data.startswith(b"\x89PNG"):
        return "png"
    if data.startswith(b"\xff\xd8"):
        return "jpg"
    if data.startswith(b"RIFF"):
        return "webp"
    return fallback


def collect_image_urls(outputs) -> list[str]:
    """Agentless conversations return the image as a URL, not a ToolFileChunk:
    tool.execution info.result is '{"url": "<signed blob url>"}' and the
    assistant message embeds it as markdown. Collect both, de-duplicated."""
    urls: list[str] = []
    for entry in outputs or []:
        info = getattr(entry, "info", None) or {}
        result = info.get("result") if isinstance(info, dict) else None
        if isinstance(result, str):
            try:
                parsed = json.loads(result)
                url = parsed.get("url") if isinstance(parsed, dict) else None
                if url and url not in urls:
                    urls.append(url)
            except json.JSONDecodeError:
                pass
        content = getattr(entry, "content", None)
        if isinstance(content, str):
            for url in re.findall(r"!\[[^\]]*\]\((https?://[^)\s]+)\)", content):
                if url not in urls:
                    urls.append(url)
    return urls


def main() -> int:
    api_key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not api_key:
        print(
            "ERROR: MISTRAL_API_KEY is not set. Add it to .env or the environment.",
            file=sys.stderr,
        )
        return 2

    prompt = " ".join(sys.argv[1:]).strip() or DEFAULT_PROMPT
    client = Mistral(api_key=api_key)

    print(f"Prompt: {prompt}")
    response = None
    agent_id = os.environ.get("MISTRAL_IMAGE_AGENT_ID", "").strip()
    if agent_id:
        print(f"Reusing agent: {agent_id}")
    else:
        try:
            agent = client.beta.agents.create(
                model="mistral-medium-latest",
                name="Image Generation Agent",
                description="Agent used to generate images.",
                instructions="Use the image generation tool when you have to create images.",
                tools=[{"type": "image_generation"}],
                completion_args={"temperature": 0.3, "top_p": 0.95},
            )
            agent_id = agent.id
            print(f"Created agent: {agent_id}")
        except Exception as e:
            # Some orgs get 403 "Creating agents is not available ... Use
            # Managed Agents instead." Fall back to an agentless conversation
            # carrying model + tools directly (supported by conversations.start).
            print(f"Agent creation failed ({e}); trying agentless conversation.")
    if agent_id:
        response = client.beta.conversations.start(agent_id=agent_id, inputs=prompt)
    else:
        response = client.beta.conversations.start(
            model="mistral-medium-latest",
            instructions="Use the image generation tool when you have to create images.",
            tools=[{"type": "image_generation"}],
            inputs=prompt,
        )
    print(f"Conversation: {response.conversation_id}")
    usage = getattr(response, "usage", None)
    if usage is not None:
        print(f"Usage: {usage}")

    saved: list[Path] = []
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    def save(data: bytes, fallback_ext: str = "png") -> Path:
        path = OUT_DIR / f"image_generated_{len(saved)}.{ext_for(data, fallback_ext)}"
        path.write_bytes(data)
        magic = "PNG" if data.startswith(b"\x89PNG") else "image"
        print(f"Saved {path} ({len(data)} bytes, {magic})")
        saved.append(path)
        return path

    for entry in response.outputs or []:
        content = getattr(entry, "content", None)
        if isinstance(content, str):
            print(f"Text: {content.strip()}")
            continue
        for chunk in content or []:
            if isinstance(chunk, str):
                print(f"Text: {chunk.strip()}")
            elif is_tool_file(chunk):
                print(f"ToolFileChunk: file_id={chunk.file_id} name={chunk.file_name}")
                save(
                    download_bytes(client, chunk.file_id),
                    (getattr(chunk, "file_type", "") or "png").lower(),
                )

    # Agentless path: no ToolFileChunk, image is behind a signed URL instead.
    if not saved:
        for url in collect_image_urls(response.outputs):
            print(f"Downloading generated image from tool result URL ({url[:80]}...)")
            save(requests.get(url, timeout=120).content, "jpg")

    if not saved:
        print(f"ERROR: no image file chunks in response outputs: {response.outputs!r}")
        return 1
    print(f"OK: generated {len(saved)} image(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
