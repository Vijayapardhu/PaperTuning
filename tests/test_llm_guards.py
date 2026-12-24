"""Guards for malformed provider responses (free-tier models sometimes
return choices=None or content=None with reasoning-only payloads)."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.openai_utils import create_chat_completion


def _client(response):
    return SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=lambda **kw: response)
        )
    )


def _msg(content=None, reasoning_content=None):
    return SimpleNamespace(content=content, reasoning_content=reasoning_content)


def test_empty_choices_raises_valueerror_not_typeerror():
    for choices in (None, []):
        response = SimpleNamespace(choices=choices, finish_reason="length")
        try:
            create_chat_completion(
                _client(response), "muse-ember-1.1:free", [{"role": "user", "content": "hi"}], {}
            )
        except ValueError:
            pass
        except TypeError as e:
            raise AssertionError(f"choices={choices!r} raised TypeError: {e}")
        else:
            raise AssertionError(f"choices={choices!r} did not raise")


def test_none_content_falls_back_to_reasoning():
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=_msg(content=None, reasoning_content="think"))],
        finish_reason="stop",
    )
    out = create_chat_completion(
        _client(response), "m", [{"role": "user", "content": "hi"}], {}
    )
    assert out == "think"


def test_normal_content_returned():
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=_msg(content="hello"))],
        finish_reason="stop",
    )
    out = create_chat_completion(
        _client(response), "m", [{"role": "user", "content": "hi"}], {}
    )
    assert out == "hello"


if __name__ == "__main__":
    test_empty_choices_raises_valueerror_not_typeerror()
    test_none_content_falls_back_to_reasoning()
    test_normal_content_returned()
    print("LLM GUARD TESTS PASSED")
