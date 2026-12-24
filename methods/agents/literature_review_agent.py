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

import hashlib
import json
import os
import re
import datetime
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional, Dict
from pydantic import BaseModel
from google.genai import types  # type: ignore

from methods.prompts.literature_review_agent import (
    literature_review_agent_writter_prompt,
)
from utils.gemini_utils import call_gemini_with_contents, parse_gemini_latex_results
from utils.llm_backend_utils import call_llm_with_contents, call_llm_with_text_prompt
from utils.scholar_utils import (
    DEFAULT_SOURCES,
    enrich_paper,
    arxiv_search,
    crossref_search,
    source_status,
)


def _cand_field(cand, name, default=None):
    """Read a field from either a CandidatePaper model or a plain dict."""
    if isinstance(cand, dict):
        return cand.get(name, default)
    return getattr(cand, name, default)


def delete_exploration_cache(output_dir: str) -> bool:
    """Remove exploration_cache.json from a literature output dir.

    Called by the pipeline after a fully successful run; the cache only
    needs to survive crashes during exploration. Returns True if removed.
    """
    path = os.path.join(output_dir, "exploration_cache.json")
    if os.path.exists(path):
        os.remove(path)
        print(">> Exploration cache deleted (pipeline completed successfully).")
        return True
    return False


class CandidatePaper(BaseModel):
    title: str
    year: Optional[int]
    reason: str


class DiscoveryResult(BaseModel):
    section_name: str
    candidates: List[CandidatePaper]


class PaperData(BaseModel):
    citation_key: str
    title: str
    authors: List[str]
    venue: str
    year: Optional[int]
    abstract: str
    citation_count: int
    found_in_section: str
    reason: str
    journal: Optional[str] = None
    volume: Optional[str] = None
    pages: Optional[str] = None
    publication_date: Optional[str] = None
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    url: Optional[str] = None
    source: Optional[str] = None
    sources: List[str] = []
    work_type: Optional[str] = None


class WriterOutput(BaseModel):
    sections_written: List[str]
    latex_code: str


class HybridLiteratureAgent:
    def __init__(
        self,
        idea_path: str,
        experimental_log_path: str,
        latex_template_path: str,
        conference_guidelines_path: str,
        output_dir: str,
        model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
        max_workers: int = 5,
        enable_api_discovery: bool = True,
        api_results_per_source: int = 5,
        enrichment_sources: tuple = DEFAULT_SOURCES,
    ):
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)

        self.model_name = model_name
        self.max_workers = max_workers
        self.enable_api_discovery = enable_api_discovery
        self.api_results_per_source = api_results_per_source
        self.enrichment_sources = tuple(enrichment_sources)
        self.context_paths = {
            "idea.md": idea_path,
            "experimental_log.md": experimental_log_path,
            "template.tex": latex_template_path,
            "conference_guidelines.md": conference_guidelines_path,
        }
        self.context_files = self._load_context_files()
        self.google_search_tool = types.Tool(google_search=types.GoogleSearch())

        self.registry_lock = threading.Lock()
        self.print_lock = threading.Lock()

        # Exploration cache: Phase 1 (discovery + enrichment) results are saved
        # to exploration_cache.json as they accumulate so a crashed/killed run
        # resumes enrichment instead of re-exploring from scratch. The CLI
        # deletes the cache after a fully successful pipeline run.
        # Disable with PAPER_EXPLORATION_CACHE=0.
        self._cache_enabled = os.environ.get("PAPER_EXPLORATION_CACHE", "1") != "0"
        self._cache_state = None

    def _safe_print(self, message: str):
        """Thread-safe printing to prevent garbled output."""
        with self.print_lock:
            print(message)

    def run(
        self,
        outline_path: str,
        cutoff_date: Optional[str] = None,
    ):
        if not cutoff_date:
            cutoff_date = datetime.datetime.now().strftime("%Y-%m")

        self._safe_print(
            f"🚀 Starting Fast Hybrid Literature Agent (Cutoff: {cutoff_date}, Threads: {self.max_workers})..."
        )

        with open(outline_path, "r") as f:
            outline = json.load(f)

        outline_output_path = f"{self.output_dir}/outline_v1.json"
        unique_papers_registry: Dict[str, PaperData] = {}
        processed_tasks = set()

        # --- PHASE 1: DISCOVERY & RETRIEVAL ---
        self._safe_print(f"📚 Phase 1: Analyzing Plan & Executing Search Tasks...")

        search_tasks = self._collect_search_tasks(outline)
        self._safe_print(
            f"    -> Identified {len(search_tasks)} distinct search tasks."
        )

        cache_key = self._exploration_cache_key(cutoff_date)
        resume_state = (
            self._load_exploration_cache(cache_key, cutoff_date)
            if self._cache_enabled
            else None
        )
        if resume_state and resume_state.get("key") != cache_key:
            resume_state["key"] = cache_key
            self._safe_print(
                "💾 Exploration cache migrated to stable key (same cutoff/materials)."
            )
        if resume_state:
            for paper_dict in resume_state.get("papers", []):
                try:
                    paper_obj = PaperData(**paper_dict)
                    unique_papers_registry[
                        self._normalize_title(paper_obj.title)
                    ] = paper_obj
                except Exception:
                    continue
            self._safe_print(
                f"💾 Exploration cache HIT ({len(resume_state.get('papers', []))} papers, "
                f"{len(resume_state.get('attempted_titles', []))} attempted, "
                f"{len(resume_state.get('candidates', []))} candidates) — "
                "resuming enrichment; discovery is not repeated."
            )
        elif self._cache_enabled:
            self._safe_print(
                "💾 Exploration cache miss — progress will be saved to "
                "exploration_cache.json (auto-deleted after a successful run)."
            )

        self._execute_tasks_in_parallel(
            search_tasks,
            outline,
            unique_papers_registry,
            processed_tasks,
            cutoff_date,
            cache_key=cache_key,
            resume_state=resume_state,
        )

        self._safe_print(
            f"\n✨ Final Count: {len(unique_papers_registry)} unique enriched papers retrieved."
        )

        # --- PHASE 2: ASSET GENERATION ---
        final_papers_list = list(unique_papers_registry.values())
        bibtex_str = self._generate_bibtex(final_papers_list)
        citation_map = self._generate_citation_map(final_papers_list)

        self._safe_print("🔄 Injecting citations back into Outline...")
        updated_outline = self._inject_citations_into_outline(
            outline, unique_papers_registry
        )

        # --- PHASE 3: WRITING ---
        self._safe_print("✍️  Phase 3: Writing Introduction & Related Work...")
        latex_content = self._synthesize_content(
            updated_outline, final_papers_list, cutoff_date
        )

        # --- PHASE 4: SAVING ---
        self._save_outputs(
            latex_content,
            bibtex_str,
            citation_map,
            updated_outline,
            outline_output_path,
        )
        self._safe_print(
            f"✅ Done! Literature Review Outputs saved to {self.output_dir}/"
        )

    def _execute_tasks_in_parallel(
        self,
        tasks,
        outline,
        registry,
        processed_tasks_set,
        cutoff_date,
        cache_key=None,
        resume_state=None,
    ):
        """Discovery + enrichment with dynamic exploration-cache updates.

        Progress is persisted after EVERY completed discovery task (Google
        and API tracked separately) and EVERY enriched candidate, so a
        killed run resumes from the exact point it reached — finished
        exploration is never repeated.
        """
        active_tasks = []
        for task in tasks:
            task_id = f"{task['section']}:{task['focus']}"
            if task_id in processed_tasks_set:
                continue
            active_tasks.append(task)
            processed_tasks_set.add(task_id)

        def _tid(task):
            return f"{task['section']}:{task['focus']}"

        # --- Dynamic cache state -------------------------------------------
        all_candidates_with_tasks = []
        attempted = set()
        google_done = set()
        discovered = set()
        if resume_state:
            # Cache hit: discovery is NEVER repeated (regardless of outline
            # or model regeneration). Cached candidates are deduped below
            # and only unattempted ones enriched, with dynamic saves
            # continuing after every candidate.
            all_candidates_with_tasks = list(resume_state.get("candidates", []))
            attempted = set(resume_state.get("attempted_titles", []))
            if self._cache_enabled:
                self._cache_state = resume_state
        elif self._cache_enabled:
            self._cache_state = {
                "key": cache_key,
                "cutoff_date": cutoff_date,
                "sources": list(self.enrichment_sources),
                "candidates": [],
                "papers": [],
                "attempted_titles": [],
                "google_done_task_ids": [],
                "discovered_task_ids": [],
                "saved_at": datetime.datetime.now().isoformat(),
            }
            self._save_exploration_cache()

        def _persist_discovery():
            if not self._cache_enabled or self._cache_state is None:
                return
            self._cache_state["candidates"] = [
                self._serialize_candidate_item(item)
                for item in all_candidates_with_tasks
            ]
            self._cache_state["google_done_task_ids"] = sorted(google_done)
            self._cache_state["discovered_task_ids"] = sorted(discovered)
            self._cache_state["saved_at"] = datetime.datetime.now().isoformat()
            self._save_exploration_cache()

        # --- Phase 1a: Google discovery (saved after each task) ----
        pending_google = (
            []
            if resume_state
            else [t for t in active_tasks if _tid(t) not in google_done]
        )
        if pending_google:
            self._safe_print(f"   🔎 Phase 1a: Google Candidates Discovery (MaxPool=10)...")
            with ThreadPoolExecutor(max_workers=10) as executor:  # Fast for Google Search!
                future_to_task = {
                    executor.submit(
                        self._process_search_task_google, task, outline, cutoff_date
                    ): task
                    for task in pending_google
                }
                for future in as_completed(future_to_task):
                    task = future_to_task[future]
                    try:
                        cands = future.result()
                        if cands:
                            for cand_item in cands:
                                all_candidates_with_tasks.append(
                                    {"cand": cand_item, "task": task}
                                )
                    except Exception as exc:
                        self._safe_print(
                            f"      ❌ Google Search failed for '{task['focus'][:20]}...': {exc}"
                        )
                    google_done.add(_tid(task))
                    _persist_discovery()

        # --- Phase 1a2: API discovery (saved after each task) ------
        if self.enable_api_discovery:
            pending_api = (
                []
                if resume_state
                else [t for t in active_tasks if _tid(t) not in discovered]
            )
            if pending_api:
                self._safe_print(
                    "   🌐 Phase 1a2: arXiv + Crossref Discovery "
                    "(real metadata, rate-limited)..."
                )
                for task in pending_api:
                    try:
                        api_cands = self._discover_candidates_api(task, cutoff_date)
                        for cand in api_cands:
                            all_candidates_with_tasks.append(
                                {"cand": cand, "task": task}
                            )
                    except Exception as exc:
                        self._safe_print(
                            f"      ❌ API discovery failed for '{task['focus'][:20]}...': {exc}"
                        )
                    discovered.add(_tid(task))
                    _persist_discovery()
        else:
            discovered.update(_tid(t) for t in active_tasks)

        all_candidates_with_tasks = self._dedupe_candidates(all_candidates_with_tasks)
        if self._cache_enabled and self._cache_state is not None:
            self._cache_state["candidates"] = [
                self._serialize_candidate_item(item)
                for item in all_candidates_with_tasks
            ]
            self._cache_state["saved_at"] = datetime.datetime.now().isoformat()
            self._save_exploration_cache()

        self._safe_print(
            f"   📊 Phase 1b: Multi-source Enrichment ({source_status()}, "
            f"{len(all_candidates_with_tasks)} candidates, rate-limited)..."
        )

        for item in all_candidates_with_tasks:
            norm_title = self._normalize_title(
                _cand_field(item["cand"], "title") or ""
            )
            if norm_title in attempted:
                continue
            self._enrich_and_register_paper(
                item["cand"], item["task"], registry, cutoff_date
            )
            attempted.add(norm_title)
            if self._cache_enabled and self._cache_state is not None:
                self._cache_state["attempted_titles"] = sorted(attempted)
                self._cache_state["papers"] = [
                    p.model_dump() for p in registry.values()
                ]
                self._cache_state["saved_at"] = datetime.datetime.now().isoformat()
                self._save_exploration_cache()

    def _exploration_cache_path(self):
        return f"{self.output_dir}/exploration_cache.json"

    def _exploration_cache_key(self, cutoff_date):
        """Stable cache key: cutoff + enrichment config + materials digest.

        Deliberately independent of the (LLM-regenerated) outline/search-task
        wording and of model names, so switching models or regenerating the
        outline never invalidates exploration progress. Changing the idea or
        experimental-log contents does invalidate it.
        """
        materials = hashlib.sha256(
            f"{self.context_files.get('idea.md', '')}\n---\n"
            f"{self.context_files.get('experimental_log.md', '')}".encode("utf-8")
        ).hexdigest()
        payload = {
            "cutoff_date": cutoff_date,
            "sources": list(self.enrichment_sources),
            "enable_api_discovery": self.enable_api_discovery,
            "api_results_per_source": self.api_results_per_source,
            "materials": materials,
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _serialize_candidate_item(item):
        cand = item["cand"]
        if hasattr(cand, "model_dump"):
            cand = cand.model_dump()
        return {"cand": cand, "task": item["task"]}

    def _load_exploration_cache(self, key, cutoff_date=None):
        path = self._exploration_cache_path()
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception as e:
            self._safe_print(f"💾 Exploration cache unreadable ({e}); ignoring.")
            return None
        if payload.get("key") == key:
            return payload
        # Legacy payloads written with the old outline-dependent key: the
        # outline may have been regenerated under a different model, which
        # must not throw away exploration. Accept when the cutoff matches
        # (candidates present); the stored key is migrated on the next save.
        if (
            cutoff_date is not None
            and payload.get("cutoff_date") == cutoff_date
            and payload.get("candidates")
        ):
            return payload
        return None

    def _save_exploration_cache(self):
        if self._cache_state is None:
            return
        path = self._exploration_cache_path()
        tmp_path = path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._cache_state, f, ensure_ascii=False, default=str)
            os.replace(tmp_path, path)
        except Exception as e:
            self._safe_print(f"💾 Exploration cache save failed: {e}")

    def _collect_search_tasks(self, outline: Dict) -> List[Dict]:
        tasks = []
        plan = outline.get("intro_related_work_plan", {})

        # 1. Introduction Macro-Tasks
        intro_strat = plan.get("introduction_strategy", {})
        for direction in intro_strat.get("search_directions", []):
            tasks.append(
                {
                    "section": "Introduction",
                    "focus": direction,
                    "context": f"Hook: {intro_strat.get('hook_hypothesis', '')}. Gap: {intro_strat.get('problem_gap_hypothesis', '')}",
                    "search_type": "exploration",
                }
            )

        # 2. Related Work Micro-Tasks
        rw_strat = plan.get("related_work_strategy", {})
        for sub in rw_strat.get("subsections", []):
            queries = sub.get("limitation_search_queries", [])
            if not queries:
                queries = [
                    f"{sub.get('subsection_title', '')} {sub.get('methodology_cluster', '')}"
                ]

            for q in queries:
                tasks.append(
                    {
                        "section": f"Related Work: {sub.get('subsection_title', 'General')}",
                        "focus": q,
                        "context": f"Mission: {sub.get('sota_investigation_mission', '')}. Hypothesis: {sub.get('limitation_hypothesis', '')}",
                        "search_type": "exploration",
                    }
                )

        # 3. Targeted Tasks (Must-Haves from Section Plan)
        blueprint = outline.get("section_plan", [])
        for section in blueprint:
            section_title = section.get("section_title", "Unknown Section")
            for subsection in section.get("subsections", []):
                sub_title = subsection.get("subsection_title", "General")
                bullets = subsection.get("content_bullets", [])
                context_str = " ".join(bullets)

                hints = subsection.get("citation_hints", [])
                for hint in hints:
                    tasks.append(
                        {
                            "section": f"{section_title} - {sub_title}",
                            "focus": hint,
                            "context": f"Must-have citation for section covering: {context_str}",
                            "search_type": "targeted",
                        }
                    )

        return tasks

    def _inject_citations_into_outline(
        self, outline: Dict, registry: Dict[str, PaperData]
    ) -> Dict:
        # Group keys by section name
        section_to_keys = {}
        for p in registry.values():
            sec = p.found_in_section
            if sec not in section_to_keys:
                section_to_keys[sec] = []
            section_to_keys[sec].append(p.citation_key)

        plan = outline.get("intro_related_work_plan", {})

        # Introduction
        intro_strat = plan.get("introduction_strategy", {})
        intro_keys = section_to_keys.get("Introduction", [])
        intro_strat["citation_candidates"] = list(set(intro_keys))

        # Related Work
        rw_strat = plan.get("related_work_strategy", {})
        for sub in rw_strat.get("subsections", []):
            key = f"Related Work: {sub.get('subsection_title', 'General')}"
            sub["citation_candidates"] = section_to_keys.get(key, [])

        # Other Sections
        blueprint = outline.get("section_plan", [])
        for section in blueprint:
            section_title = section.get("section_title", "Unknown Section")
            for sub in section.get("subsections", []):
                sub_title = sub.get("subsection_title", "General")
                key = f"{section_title} - {sub_title}"
                sub["citation_candidates"] = section_to_keys.get(key, [])
                if "citation_hints" in sub:
                    del sub["citation_hints"]

        return outline

    def _process_search_task_google(self, task, outline, cutoff_date) -> list:
        if task.get("search_type") == "targeted":
            self._safe_print(
                f"   🎯 Targeted Search [{task['section']}]: '{task['focus']}'"
            )
        else:
            self._safe_print(
                f"   🔎 Exploration [{task['section']}]: '{task['focus']}'"
            )

        retry_count = 0
        while retry_count < 3:
            try:
                candidates = self._discover_candidates(task, outline, cutoff_date)
                if candidates:
                    return candidates
                retry_count += 1
            except Exception as e:
                retry_count += 1
        return []

    def _discover_candidates_api(self, task, cutoff_date) -> List[Dict]:
        """Real discovery through the arXiv and Crossref APIs.

        Returns candidate dicts that carry the already-fetched metadata record,
        so enrichment does not have to query the same source twice.
        """
        focus = task["focus"]
        candidates: List[Dict] = []

        for rec in arxiv_search(
            focus,
            max_results=self.api_results_per_source,
            cutoff_date=cutoff_date,
        ):
            candidates.append(
                {
                    "title": rec["title"],
                    "year": rec["year"],
                    "reason": f"arXiv search match for: {focus}",
                    "record": rec,
                }
            )

        for rec in crossref_search(
            focus,
            rows=self.api_results_per_source,
            cutoff_date=cutoff_date,
        ):
            candidates.append(
                {
                    "title": rec["title"],
                    "year": rec["year"],
                    "reason": f"Crossref search match for: {focus}",
                    "record": rec,
                }
            )

        if candidates:
            self._safe_print(
                f"      🌐 {len(candidates)} API candidates for [{task['section']}] "
                f"'{focus[:40]}'"
            )
        return candidates

    def _dedupe_candidates(self, candidates_with_tasks: List[Dict]) -> List[Dict]:
        """Drop repeated titles, preferring candidates that carry a record."""
        by_title: Dict[str, Dict] = {}
        for item in candidates_with_tasks:
            cand = item["cand"]
            title = _cand_field(cand, "title") or ""
            key = self._normalize_title(title)
            if not key:
                continue
            existing = by_title.get(key)
            if existing is None:
                by_title[key] = item
                continue
            existing_rec = _cand_field(existing["cand"], "record")
            new_rec = _cand_field(cand, "record")
            if new_rec and not existing_rec:
                by_title[key] = item
        return list(by_title.values())

    def _enrich_and_register_paper(self, cand, task, registry, cutoff_date):
        cand_title = _cand_field(cand, "title")
        cand_year = _cand_field(cand, "year")
        cand_reason = _cand_field(cand, "reason") or ""
        prefetched = _cand_field(cand, "record")

        if not cand_title:
            return

        norm_title = self._normalize_title(cand_title)

        with self.registry_lock:
            if norm_title in registry:
                return

        try:
            record = enrich_paper(
                cand_title,
                cand_year,
                cutoff_date,
                sources=self.enrichment_sources,
                prefetched=prefetched,
            )

            if not record:
                return

            if not self._is_paper_allowed(record, cutoff_date):
                return

            if not record.get("abstract"):
                return

            abstract_text = record.get("abstract") or ""
            if len(abstract_text) > 1500:
                abstract_text = abstract_text[:1500] + "... [Truncated]"

            full_obj = PaperData(
                citation_key=self._generate_key(
                    record.get("authors", []),
                    record.get("year"),
                    record["title"],
                ),
                title=record["title"],
                authors=record.get("authors") or [],
                venue=record.get("venue") or "arXiv",
                year=record.get("year") or cand_year,
                abstract=abstract_text,
                citation_count=record.get("citation_count") or 0,
                found_in_section=task["section"],
                reason=cand_reason,
                journal=record.get("journal"),
                volume=record.get("volume"),
                pages=record.get("pages"),
                publication_date=record.get("publication_date"),
                doi=record.get("doi"),
                arxiv_id=record.get("arxiv_id"),
                url=record.get("url"),
                source=record.get("source"),
                sources=record.get("sources") or [],
                work_type=record.get("work_type"),
            )

            final_norm_title = self._normalize_title(full_obj.title)

            with self.registry_lock:
                if final_norm_title not in registry:
                    registry[final_norm_title] = full_obj
                    self._safe_print(
                        f"      -> 📚 Added paper [{'+'.join(full_obj.sources) or '?'}]: "
                        f"{full_obj.title}"
                    )
        except Exception as e:
            self._safe_print(f"      ⚠️ Enrichment failed for '{cand_title[:40]}': {e}")

    def _is_paper_allowed(self, s2_data: Dict, cutoff_date_str: str) -> bool:
        if not cutoff_date_str:
            return True

        c_parts = [int(x) for x in cutoff_date_str.split("-")]
        c_y = c_parts[0]
        c_m = c_parts[1] if len(c_parts) > 1 else 12
        c_d = c_parts[2] if len(c_parts) > 2 else 1

        p_y, p_m, p_d = None, None, None
        if s2_data.get("publicationDate"):
            try:
                p_parts = [int(x) for x in str(s2_data["publicationDate"]).split("-")]
                p_y = p_parts[0]
                p_m = p_parts[1] if len(p_parts) > 1 else None
                p_d = p_parts[2] if len(p_parts) > 2 else None
            except:
                pass

        if p_y is None and s2_data.get("year"):
            p_y = int(s2_data["year"])

        if p_y is None:
            return True
        if p_y > c_y:
            return False
        if p_y < c_y:
            return True
        if p_m is None:
            return True
        if p_m > c_m:
            return False
        if p_m < c_m:
            return True
        if p_d is None:
            return True
        if p_d > c_d:
            return False

        return True

    def _discover_candidates(self, task, outline, cutoff_date) -> List[CandidatePaper]:
        intro_plan = outline.get("intro_related_work_plan", {}).get(
            "introduction_strategy", {}
        )
        core_problem = intro_plan.get("problem_gap_hypothesis", "N/A")

        if task.get("search_type") == "targeted":
            prompt = f"""
            Identify the SPECIFIC academic paper described by this hint: "{task['focus']}".
            
            CONTEXT: {task['context']}
            CUTOFF DATE: Published BEFORE {cutoff_date}
            
            INSTRUCTIONS:
            1. Use Google Search to find the EXACT title and year of this paper.
            2. If the hint refers to a dataset, model architecture, or baseline (e.g., "research paper introducing..."), you MUST find the primary, original paper that introduced it.
            3. Return EXACTLY 1 candidate paper that matches best.

            YOU MUST return the results in json format (```json content```) following this schema:
            {DiscoveryResult.model_json_schema()}
            """
        else:
            prompt = f"""
            Find 10-15 highly relevant, influential academic papers matching the search task. Do not force results; only return strictly relevant papers.
            
            SEARCH TASK: {task['focus']}
            CONTEXT FOR TASK: {task['context']}
            BROADER PROJECT PROBLEM: {core_problem}
            CUTOFF DATE: Published BEFORE {cutoff_date}
            
            INSTRUCTIONS:
            1. Use Google Search to find REAL papers (ArXiv, CVPR, NeurIPS, ICML, ICLR, etc.).
            2. Only return papers published in top-tier conferences or journals, or highly-cited works, or the exact state-of-the-art relevant to the task.

            YOU MUST return the results in json format (```json content```) following this schema:
            {DiscoveryResult.model_json_schema()}
            """

        response_dict = call_llm_with_text_prompt(
            prompt=prompt,
            model_name=self.model_name,
            return_json=True,
            check_parsed_response_not_none=False,
        )

        if response_dict["parsed_response"]:
            return response_dict["parsed_response"].get("candidates", [])
        return []

    def _synthesize_content(self, outline, papers: List[PaperData], cutoff_date: str):
        paper_keys = [p.citation_key for p in papers]
        papers_payload = [p.model_dump() for p in papers]

        context_payload = {
            "template.tex": self.context_files.get("template.tex", ""),
            "intro_related_work_plan": outline.get("intro_related_work_plan", {}),
            "project_idea": self.context_files.get("idea.md", ""),
            "project_experimental_log": self.context_files.get(
                "experimental_log.md", ""
            ),
            "citation_checklist": paper_keys,
            "collected_papers": papers_payload,
        }

        writer_system_prompt = literature_review_agent_writter_prompt.format(
            paper_count=len(papers),
            min_cite_paper_count=int(len(papers) * 0.9),
            cutoff_date=cutoff_date,
        )

        user_prompt = "Generate the LaTeX for Introduction and Related Work sections."
        response_dict = call_llm_with_contents(
            contents=[user_prompt, json.dumps(context_payload)],
            model_name=self.model_name,
            system_prompt=writer_system_prompt,
            result_parsing_func=parse_gemini_latex_results,
        )
        return response_dict["parsed_response"]

    def _generate_key(self, authors_raw, year, title):
        if not authors_raw:
            first_author = "Unknown"
        elif isinstance(authors_raw[0], dict):
            first_author = authors_raw[0]["name"].split()[-1]
        else:
            first_author = str(authors_raw[0]).split()[-1]

        clean_author = re.sub(r"[^a-zA-Z]", "", first_author).capitalize()
        year_str = str(year) if year else "2024"
        clean_title_str = re.sub(r"[^a-zA-Z0-9\s]", "", title.lower())
        words = clean_title_str.split()
        stopwords = {
            "the",
            "a",
            "an",
            "in",
            "on",
            "at",
            "for",
            "to",
            "of",
            "and",
            "is",
            "are",
            "with",
            "by",
            "study",
        }
        meaningful = [w.capitalize() for w in words if w not in stopwords]
        title_part = "".join(meaningful[:2]) if meaningful else "Paper"
        return f"{clean_author}{year_str}{title_part}"

    def _generate_bibtex(self, papers: List[PaperData]) -> str:
        entries = []
        seen_keys = set()
        for p in papers:
            base_key = p.citation_key
            unique_key = base_key
            suffix = "a"
            while unique_key in seen_keys:
                unique_key = f"{base_key}{suffix}"
                suffix = chr(ord(suffix) + 1)
            p.citation_key = unique_key
            seen_keys.add(unique_key)

            author_str = " and ".join(p.authors) if p.authors else "Unknown"
            entry_type = "article" if p.journal else "inproceedings"

            entry = f"@{entry_type}{{{p.citation_key},\n  title={{{p.title}}},\n  author={{{author_str}}},\n"
            if p.journal:
                entry += f"  journal={{{p.journal}}},\n"
            else:
                entry += f"  booktitle={{{p.venue}}},\n"
            entry += f"  year={{{p.year}}}"
            if p.volume:
                entry += f",\n  volume={{{p.volume}}}"
            if p.pages:
                entry += f",\n  pages={{{p.pages}}}"
            if p.doi:
                entry += f",\n  doi={{{p.doi}}}"
            if p.arxiv_id:
                entry += f",\n  eprint={{{p.arxiv_id}}}"
            if p.url:
                entry += f",\n  url={{{p.url}}}"
            entry += "\n}"
            entries.append(entry)
        return "\n\n".join(entries)

    def _generate_citation_map(self, papers: List[PaperData]) -> Dict[str, Dict]:
        return {
            p.citation_key: {
                "citation_key": p.citation_key,
                "title": p.title,
                "authors": p.authors,
                "venue": p.venue,
                "year": p.year,
                "abstract": p.abstract.strip(),
                "doi": p.doi,
                "arxiv_id": p.arxiv_id,
                "url": p.url,
                "source": p.source,
                "sources": p.sources,
                "citation_count": p.citation_count,
                "found_in_section": p.found_in_section,
                "reason": p.reason,
            }
            for p in papers
            if p.abstract
        }

    def _save_outputs(self, latex, bibtex, citation_map, outline, outline_path):
        with open(
            f"{self.output_dir}/updated_template.tex", "w", encoding="utf-8"
        ) as f:
            f.write(latex)
        with open(f"{self.output_dir}/references.bib", "w", encoding="utf-8") as f:
            f.write(bibtex)
        with open(f"{self.output_dir}/citation_map.json", "w", encoding="utf-8") as f:
            json.dump(citation_map, f, indent=4)
        with open(outline_path, "w", encoding="utf-8") as f:
            json.dump(outline, f, indent=4)

    def _load_context_files(self) -> Dict[str, str]:
        loaded = {}
        for name, path in self.context_paths.items():
            if os.path.exists(path):
                with open(path, "r") as f:
                    loaded[name] = f.read()
            else:
                loaded[name] = ""
        return loaded

    def _normalize_title(self, title):
        return re.sub(r"[^a-z0-9]", "", title.lower())
