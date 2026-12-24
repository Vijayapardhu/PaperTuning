"""Exploration cache tests for HybridLiteratureAgent.

Covers: cache-key sensitivity, resume-from-cache skipping discovery while
still enriching remaining candidates, and key-mismatch falling back to a
fresh exploration that rewrites the cache.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import methods.agents.literature_review_agent as lit_mod
from methods.agents.literature_review_agent import (
    HybridLiteratureAgent,
    PaperData,
    delete_exploration_cache,
)

OUTLINE = {
    "intro_related_work_plan": {
        "introduction_strategy": {
            "search_directions": ["specification transparency surveys"],
            "hook_hypothesis": "hook",
            "problem_gap_hypothesis": "gap",
        },
        "related_work_strategy": {"subsections": []},
    },
    "section_plan": [],
}


def _make_agent(tmp):
    outline_path = os.path.join(tmp, "outline.json")
    with open(outline_path, "w", encoding="utf-8") as f:
        json.dump(OUTLINE, f)
    agent = HybridLiteratureAgent(
        idea_path=os.path.join(tmp, "nope.md"),
        experimental_log_path=os.path.join(tmp, "nope.md"),
        latex_template_path=os.path.join(tmp, "nope.tex"),
        conference_guidelines_path=os.path.join(tmp, "nope.md"),
        output_dir=os.path.join(tmp, "lit_output"),
    )
    return agent, outline_path


def _boom(*args, **kwargs):
    raise AssertionError("discovery must not run on a cache hit")


def test_cache_key_sensitivity():
    with tempfile.TemporaryDirectory() as tmp:
        agent, _ = _make_agent(tmp)
        key = agent._exploration_cache_key("2026-12")
        assert key == agent._exploration_cache_key("2026-12")
        # Cutoff change invalidates
        assert key != agent._exploration_cache_key("2025-01")
        # Materials (idea log) content change invalidates; outline wording
        # and model names deliberately do not (key ignores both).
        idea2 = os.path.join(tmp, "idea2.md")
        with open(idea2, "w", encoding="utf-8") as f:
            f.write("completely different topic")
        agent2 = HybridLiteratureAgent(
            idea_path=idea2,
            experimental_log_path=os.path.join(tmp, "nope.md"),
            latex_template_path=os.path.join(tmp, "nope.tex"),
            conference_guidelines_path=os.path.join(tmp, "nope.md"),
            output_dir=os.path.join(tmp, "lit2"),
        )
        assert key != agent2._exploration_cache_key("2026-12")


def test_resume_from_cache_skips_discovery():
    with tempfile.TemporaryDirectory() as tmp:
        agent, outline_path = _make_agent(tmp)
        tasks = agent._collect_search_tasks(OUTLINE)
        key = agent._exploration_cache_key("2026-12")

        cached_paper = PaperData(
            citation_key="Smith2024Specification",
            title="Specification Transparency in AI Systems",
            authors=["Ann Smith"],
            venue="arXiv",
            year=2024,
            abstract="A study of vendor spec disclosure.",
            citation_count=10,
            found_in_section="Introduction",
            reason="cached",
        ).model_dump()
        payload = {
            "key": key,
            "cutoff_date": "2026-12",
            "candidates": [
                {
                    "cand": {
                        "title": cached_paper["title"],
                        "year": 2024,
                        "reason": "cached",
                    },
                    "task": tasks[0],
                },
                {
                    "cand": {
                        "title": "Second Paper on Disclosure",
                        "year": 2023,
                        "reason": "pending",
                    },
                    "task": tasks[0],
                },
            ],
            "papers": [cached_paper],
            "attempted_titles": [
                agent._normalize_title(cached_paper["title"])
            ],
        }
        with open(agent._exploration_cache_path(), "w", encoding="utf-8") as f:
            json.dump(payload, f)

        agent._process_search_task_google = _boom
        agent._discover_candidates_api = _boom
        agent._synthesize_content = lambda outline, papers, cutoff: "LATEX"

        def fake_enrich(title, year=None, cutoff=None, sources=None, prefetched=None):
            assert title == "Second Paper on Disclosure"
            return {
                "title": title,
                "authors": ["Bob Jones"],
                "year": 2023,
                "venue": "arXiv",
                "abstract": "Second abstract.",
                "citation_count": 3,
                "sources": ["arxiv"],
            }

        orig = lit_mod.enrich_paper
        lit_mod.enrich_paper = fake_enrich
        try:
            agent.run(outline_path, cutoff_date="2026-12")
        finally:
            lit_mod.enrich_paper = orig

        with open(
            os.path.join(agent.output_dir, "references.bib"), encoding="utf-8"
        ) as f:
            bib = f.read()
        assert "Specification Transparency in AI Systems" in bib
        assert "Second Paper on Disclosure" in bib

        with open(agent._exploration_cache_path(), encoding="utf-8") as f:
            saved = json.load(f)
        assert len(saved["papers"]) == 2
        assert len(saved["attempted_titles"]) == 2


def test_key_mismatch_reexplores_and_rewrites_cache():
    with tempfile.TemporaryDirectory() as tmp:
        agent, outline_path = _make_agent(tmp)
        with open(agent._exploration_cache_path(), "w", encoding="utf-8") as f:
            json.dump({"key": "stale-key", "candidates": [{"cand": {}, "task": {}}]}, f)

        agent._process_search_task_google = lambda *a, **k: []
        agent._discover_candidates_api = lambda *a, **k: []
        agent._synthesize_content = lambda outline, papers, cutoff: "LATEX"
        agent.run(outline_path, cutoff_date="2026-12")

        tasks = agent._collect_search_tasks(OUTLINE)
        expected_key = agent._exploration_cache_key("2026-12")
        with open(agent._exploration_cache_path(), encoding="utf-8") as f:
            saved = json.load(f)
        assert saved["key"] == expected_key
        assert saved["candidates"] == []


def test_corrupt_cache_ignored():
    with tempfile.TemporaryDirectory() as tmp:
        agent, _ = _make_agent(tmp)
        with open(agent._exploration_cache_path(), "w", encoding="utf-8") as f:
            f.write("{not json")
        assert agent._load_exploration_cache("any-key") is None


def test_delete_exploration_cache():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "exploration_cache.json")
        assert delete_exploration_cache(tmp) is False
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        assert delete_exploration_cache(tmp) is True
        assert not os.path.exists(path)
        assert delete_exploration_cache(tmp) is False


def _fake_enrich(title, year=None, cutoff=None, sources=None, prefetched=None):
    return {
        "title": title,
        "authors": ["Bob Jones"],
        "year": year or 2023,
        "venue": "arXiv",
        "abstract": "Abstract text.",
        "citation_count": 3,
        "sources": ["arxiv"],
    }


def test_dynamic_partial_discovery_resume():
    """Cache saved mid-discovery: finished tasks are not re-explored."""
    with tempfile.TemporaryDirectory() as tmp:
        agent, outline_path = _make_agent(tmp)
        tasks = agent._collect_search_tasks(OUTLINE)
        key = agent._exploration_cache_key("2026-12")
        tid = f"{tasks[0]['section']}:{tasks[0]['focus']}"
        payload = {
            "key": key,
            "cutoff_date": "2026-12",
            "candidates": [
                {
                    "cand": {
                        "title": "Partially Discovered Paper",
                        "year": 2023,
                        "reason": "dyn",
                    },
                    "task": tasks[0],
                }
            ],
            "papers": [],
            "attempted_titles": [],
            "google_done_task_ids": [tid],
            "discovered_task_ids": [tid],
        }
        with open(agent._exploration_cache_path(), "w", encoding="utf-8") as f:
            json.dump(payload, f)

        agent._process_search_task_google = _boom
        agent._discover_candidates_api = _boom
        agent._synthesize_content = lambda outline, papers, cutoff: "LATEX"
        orig = lit_mod.enrich_paper
        lit_mod.enrich_paper = _fake_enrich
        try:
            agent.run(outline_path, cutoff_date="2026-12")
        finally:
            lit_mod.enrich_paper = orig

        with open(agent._exploration_cache_path(), encoding="utf-8") as f:
            saved = json.load(f)
        assert len(saved["attempted_titles"]) == 1
        assert len(saved["papers"]) == 1
        assert saved["discovered_task_ids"] == [tid]


def test_dynamic_saves_during_run():
    """Cache is written incrementally (init + per-task + per-candidate)."""
    with tempfile.TemporaryDirectory() as tmp:
        agent, outline_path = _make_agent(tmp)
        tasks = agent._collect_search_tasks(OUTLINE)
        tid = f"{tasks[0]['section']}:{tasks[0]['focus']}"

        saves = []
        orig_save = agent._save_exploration_cache

        def counting_save():
            saves.append(1)
            orig_save()

        agent._save_exploration_cache = counting_save
        agent._process_search_task_google = lambda *a, **k: [
            lit_mod.CandidatePaper(
                title="Dynamic Discovery Paper", year=2023, reason="dyn"
            )
        ]
        agent._discover_candidates_api = lambda *a, **k: []
        agent._synthesize_content = lambda outline, papers, cutoff: "LATEX"
        orig = lit_mod.enrich_paper
        lit_mod.enrich_paper = _fake_enrich
        try:
            agent.run(outline_path, cutoff_date="2026-12")
        finally:
            lit_mod.enrich_paper = orig

        assert len(saves) >= 4, f"expected incremental saves, got {len(saves)}"
        with open(agent._exploration_cache_path(), encoding="utf-8") as f:
            saved = json.load(f)
        assert saved["google_done_task_ids"] == [tid]
        assert saved["discovered_task_ids"] == [tid]
        assert len(saved["papers"]) == 1
        assert saved["candidates"][0]["cand"]["title"] == "Dynamic Discovery Paper"


def test_legacy_cache_accepted_by_cutoff():
    """Payloads written with the old outline-dependent key still resume
    when the cutoff matches (outline regenerated under a new model must
    not throw away exploration); discovery must not re-run."""
    with tempfile.TemporaryDirectory() as tmp:
        agent, outline_path = _make_agent(tmp)
        tasks = agent._collect_search_tasks(OUTLINE)
        payload = {
            "key": "0ld0utlinehash",
            "cutoff_date": "2026-12",
            "candidates": [
                {
                    "cand": {
                        "title": "Legacy Cached Paper",
                        "year": 2023,
                        "reason": "legacy",
                    },
                    "task": tasks[0],
                }
            ],
            "papers": [],
            "attempted_titles": [],
        }
        with open(agent._exploration_cache_path(), "w", encoding="utf-8") as f:
            json.dump(payload, f)

        agent._process_search_task_google = _boom
        agent._discover_candidates_api = _boom
        agent._synthesize_content = lambda outline, papers, cutoff: "LATEX"
        orig = lit_mod.enrich_paper
        lit_mod.enrich_paper = _fake_enrich
        try:
            agent.run(outline_path, cutoff_date="2026-12")
        finally:
            lit_mod.enrich_paper = orig

        with open(agent._exploration_cache_path(), encoding="utf-8") as f:
            saved = json.load(f)
        assert saved["key"] == agent._exploration_cache_key("2026-12")
        assert len(saved["papers"]) == 1
        assert len(saved["attempted_titles"]) == 1


if __name__ == "__main__":
    test_cache_key_sensitivity()
    test_resume_from_cache_skips_discovery()
    test_key_mismatch_reexplores_and_rewrites_cache()
    test_corrupt_cache_ignored()
    test_delete_exploration_cache()
    test_dynamic_partial_discovery_resume()
    test_dynamic_saves_during_run()
    test_legacy_cache_accepted_by_cutoff()
    print("EXPLORATION CACHE TESTS PASSED")
