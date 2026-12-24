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

"""End-to-end provider verification.

Run:  python tests/verify_providers.py

For every enabled+verified provider that has a decryptable BYOK key it sends one
minimal authenticated prompt through the pipeline's real entry point
(call_llm_with_text_prompt) exactly as the orchestrator would configure it
(PAPER_LLM_*), and prints the observed result. A model list or a status code is
not proof — this is.

Requires BYOK_ENCRYPTION_KEY (read from web/.env.local) and the dev database.
"""

import os
import sys
import time

import psycopg
from psycopg.rows import dict_row

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "services", "orchestrator"))

for _line in open(os.path.join(REPO, "web", ".env.local"), encoding="utf-8").read().splitlines():
    if _line.strip().startswith("BYOK_ENCRYPTION_KEY="):
        os.environ["BYOK_ENCRYPTION_KEY"] = _line.split("=", 1)[1].strip().strip('"')

import worker  # noqa: E402
import utils.openai_utils as ou  # noqa: E402
from utils.llm_backend_utils import call_llm_with_text_prompt  # noqa: E402

PROMPT = 'Reply with exactly this JSON and nothing else: {"ok": true}'


def configured(provider: dict, key: str, model: str) -> None:
    """Configure the child environment exactly as the worker does."""
    os.environ["PAPER_SAAS_MODE"] = "1"
    os.environ["PAPER_LLM_PROVIDER"] = provider["id"]
    os.environ["PAPER_LLM_MODEL"] = model
    os.environ["PAPER_LLM_BASE_URL"] = provider["baseUrl"]
    os.environ["PAPER_LLM_API_KEY"] = key
    os.environ["PAPER_LLM_AUTH"] = provider["auth"]
    ou._llm_client = None  # per-provider client


def pick_model(provider_id: str, key: str, base: str) -> str | None:
    if provider_id in worker.PROVIDER_MODELS:
        return worker.PROVIDER_MODELS[provider_id]
    from openai import OpenAI

    try:
        ids = [m.id for m in OpenAI(api_key=key, base_url=base, timeout=20, max_retries=0).models.list()]
    except Exception:  # noqa: BLE001
        return None
    chat = [i for i in ids if not any(x in i for x in ("embed", "rerank", "guard", "whisper"))]
    return chat[0] if chat else None


def main() -> int:
    conn = psycopg.connect("postgres://postgres@127.0.0.1:5432/paper_orchestra_dev", row_factory=dict_row)
    with conn.cursor() as cur:
        cur.execute('SELECT id, "baseUrl", auth FROM providers WHERE enabled AND verified ORDER BY id')
        providers = cur.fetchall()
        cur.execute("SELECT provider, cipher_text FROM byok_keys ORDER BY provider")
        keys: dict[str, list[str]] = {}
        for row in cur.fetchall():
            candidates = keys.setdefault(row["provider"], [])
            try:
                candidates.append(worker.decrypt_byok(row["cipher_text"]))
            except Exception as exc:  # noqa: BLE001
                print(f"  ! {row['provider']}: one stored key is undecryptable ({exc})")

    passed = failed = skipped = 0
    for provider in providers:
        pid = provider["id"]
        candidates = keys.get(pid) or []
        if not candidates:
            print(f"\n{pid:<16} SKIP (no BYOK key)")
            skipped += 1
            continue
        key = candidates[0]
        model = pick_model(pid, key, provider["baseUrl"])
        if not model:
            print(f"\n{pid:<16} SKIP (no default model and /models unavailable)")
            skipped += 1
            continue
        configured(provider, key, model)
        t0 = time.time()
        try:
            out = call_llm_with_text_prompt(
                prompt=PROMPT, model_name=model, return_json=True
            )
            dt = time.time() - t0
            print(f"\n{pid:<16} PASS {dt:5.1f}s  model={model}  auth={provider['auth']}")
            print(f"    observed: {str(out['parsed_response'])[:160]}")
            passed += 1
        except Exception as exc:  # noqa: BLE001
            dt = time.time() - t0
            print(f"\n{pid:<16} FAIL {dt:5.1f}s  model={model}  auth={provider['auth']}")
            print(f"    error: {type(exc).__name__}: {str(exc)[:200]}")
            failed += 1

    print(f"\n=== providers: {passed} passed, {failed} failed, {skipped} skipped ===")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
