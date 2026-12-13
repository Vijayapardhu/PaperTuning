"""Verify paper-orchestra routes NVIDIA model names through OpenCode's NVIDIA API.

Requires NVIDIA_API_KEY in the environment (or .env). Prints SKIP if absent.
Run:  python test_nvidia_routing.py
"""
import os
import sys

NVIDIA_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"


def main():
    if not os.environ.get("NVIDIA_API_KEY"):
        print("SKIP: NVIDIA_API_KEY not set; set it to run the NVIDIA routing test.")
        return 0

    # Path 1: unified llm_backend (used by outline/section-writing/etc.)
    from utils.llm_backend_utils import call_llm_with_text_prompt

    r1 = call_llm_with_text_prompt(
        prompt="Say hello in one sentence.",
        model_name=NVIDIA_MODEL,
        return_json=False,
        check_parsed_response_not_none=False,
    )
    text1 = r1.get("raw_response") or ""
    assert text1.strip(), "unified backend returned empty response"
    print("OK unified backend:", repr(text1))

    # Path 2: gemini_utils chokepoint (used by content_refinement/paper_banana/agent_review)
    from utils.gemini_utils import call_gemini_with_text_prompt

    r2 = call_gemini_with_text_prompt(
        prompt='Return ONLY valid JSON: {"ping":"pong"}',
        model_name=NVIDIA_MODEL,
    )
    parsed2 = r2.get("parsed_response")
    assert parsed2 == {"ping": "pong"}, parsed2
    print("OK gemini_utils chokepoint:", parsed2)

    print("ALL NVIDIA ROUTING CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
