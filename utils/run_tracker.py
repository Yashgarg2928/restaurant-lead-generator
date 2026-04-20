"""
📊 Run Tracker — Writes live step-by-step output to run_output.json.

Updated after every step so you can open the file mid-run and see
exactly what data has been produced so far.

Structure of run_output.json:
{
  "meta": { run_id, started_at, city, llm_provider, status },
  "step1_problem_analysis": { keywords, scoring_criteria, search_queries, problem_categories },
  "step2_restaurants": { total_found, after_filters, restaurants: [...] },
  "step3_reviews": { total_with_reviews, restaurants: [{ name, review_count, reviews: [...] }] },
  "step4_analysis": { restaurants: [{ name, relevance_score, matching_issues, key_quotes, summary }] },
  "step5_scoring": { total_leads, qualified_leads, leads: [{ name, score, priority, breakdown }] },
  "step6_output": { csv_file, sheets_success },
  "summary": { hot, warm, cool, elapsed_seconds, finished_at }
}
"""

import json
import os
from datetime import datetime
from dataclasses import asdict

from utils.logger import logger

OUTPUT_FILE = "run_output.json"


class RunTracker:
    """Tracks and persists pipeline output after each step."""

    def __init__(self):
        self._data: dict = {}

    def start(self, city: str, problem: str, llm_provider: str):
        """Initialize a fresh run."""
        self._data = {
            "meta": {
                "run_id": datetime.now().strftime("%Y%m%d_%H%M%S"),
                "started_at": datetime.now().isoformat(),
                "city": city,
                "problem_preview": problem.strip()[:200],
                "llm_provider": llm_provider,
                "status": "running",
            },
            "step1_problem_analysis": None,
            "step2_restaurants": None,
            "step3_reviews": None,
            "step4_analysis": None,
            "step5_scoring": None,
            "step6_output": None,
            "summary": None,
        }
        self._save()
        logger.info(f"📝 Run tracker started → {OUTPUT_FILE}")

    # ------------------------------------------------------------------
    # Step 1 — Problem Analysis
    # ------------------------------------------------------------------
    def save_step1(self, analysis: dict):
        self._data["step1_problem_analysis"] = {
            "search_keywords": analysis.get("search_keywords", {}),
            "scoring_criteria": analysis.get("scoring_criteria", []),
            "search_queries": analysis.get("search_queries", []),
            "problem_categories": analysis.get("problem_categories", []),
        }
        self._save()

    # ------------------------------------------------------------------
    # Step 2 — Restaurant Discovery
    # ------------------------------------------------------------------
    def save_step2(self, all_restaurants: list, filtered: list):
        self._data["step2_restaurants"] = {
            "total_found": len(all_restaurants),
            "after_filters": len(filtered),
            "restaurants": [
                {
                    "name": r.name,
                    "address": r.address,
                    "rating": r.rating,
                    "total_reviews": r.total_reviews,
                    "phone": r.phone,
                    "website": r.website,
                    "category": r.category,
                    "maps_url": r.maps_url,
                    "place_id": r.place_id,
                }
                for r in filtered
            ],
        }
        self._save()

    # ------------------------------------------------------------------
    # Step 3 — Review Fetching (updated incrementally per restaurant)
    # ------------------------------------------------------------------
    def init_step3(self):
        self._data["step3_reviews"] = {
            "total_with_reviews": 0,
            "restaurants": [],
        }
        self._save()

    def add_step3_restaurant(self, restaurant, reviews: list):
        """Call this after each restaurant's reviews are fetched."""
        entry = {
            "name": restaurant.name,
            "address": restaurant.address,
            "rating": restaurant.rating,
            "review_count": len(reviews),
            "reviews": [
                {
                    "author": r.author,
                    "rating": r.rating,
                    "date": r.date,
                    "text": r.text[:500],   # truncate long reviews
                    "likes": r.likes,
                }
                for r in reviews
            ],
        }
        self._data["step3_reviews"]["restaurants"].append(entry)
        self._data["step3_reviews"]["total_with_reviews"] = len(
            self._data["step3_reviews"]["restaurants"]
        )
        self._save()

    # ------------------------------------------------------------------
    # Step 4 — LLM Review Analysis (updated incrementally per restaurant)
    # ------------------------------------------------------------------
    def init_step4(self):
        self._data["step4_analysis"] = {"restaurants": []}
        self._save()

    def add_step4_result(self, restaurant, result: dict):
        """Call this after each restaurant is analyzed."""
        entry = {
            "name": restaurant.name,
            "address": restaurant.address,
            "rating": restaurant.rating,
            "relevance_score": result.get("relevance_score", 0),
            "matching_issues": result.get("matching_issues", []),
            "key_quotes": result.get("key_quotes", []),
            "summary": result.get("summary", ""),
            "recommended_pitch": result.get("recommended_pitch", ""),
        }
        self._data["step4_analysis"]["restaurants"].append(entry)
        self._save()

    # ------------------------------------------------------------------
    # Step 5 — Lead Scoring
    # ------------------------------------------------------------------
    def save_step5(self, leads: list):
        scored = []
        for lead in leads:
            r = lead["restaurant"]
            s = lead["score"]
            a = lead["analysis"]
            scored.append({
                "name": r.name,
                "address": r.address,
                "rating": r.rating,
                "total_reviews": r.total_reviews,
                "phone": r.phone,
                "website": r.website,
                "maps_url": r.maps_url,
                "lead_score": s["lead_score"],
                "priority": s["priority"],
                "is_qualified": s["is_qualified"],
                "score_breakdown": s["breakdown"],
                "summary": a.get("summary", ""),
                "recommended_pitch": a.get("recommended_pitch", ""),
                "matching_issues": a.get("matching_issues", []),
                "key_quotes": a.get("key_quotes", []),
            })

        qualified = [l for l in scored if l["is_qualified"]]
        self._data["step5_scoring"] = {
            "total_leads": len(scored),
            "qualified_leads": len(qualified),
            "hot": sum(1 for l in qualified if "Hot" in l["priority"]),
            "warm": sum(1 for l in qualified if "Warm" in l["priority"]),
            "cool": sum(1 for l in qualified if "Cool" in l["priority"]),
            "leads": scored,
        }
        self._save()

    # ------------------------------------------------------------------
    # Step 6 — Output
    # ------------------------------------------------------------------
    def save_step6(self, csv_file: str, sheets_success: bool):
        self._data["step6_output"] = {
            "csv_file": csv_file,
            "sheets_success": sheets_success,
        }
        self._save()

    # ------------------------------------------------------------------
    # Final summary
    # ------------------------------------------------------------------
    def finish(self, elapsed: float):
        scoring = self._data.get("step5_scoring") or {}
        self._data["summary"] = {
            "total_restaurants_analyzed": scoring.get("total_leads", 0),
            "qualified_leads": scoring.get("qualified_leads", 0),
            "hot": scoring.get("hot", 0),
            "warm": scoring.get("warm", 0),
            "cool": scoring.get("cool", 0),
            "elapsed_seconds": round(elapsed, 1),
            "finished_at": datetime.now().isoformat(),
        }
        self._data["meta"]["status"] = "completed"
        self._save()
        logger.info(f"📝 Run output saved → {OUTPUT_FILE}")

    def mark_failed(self, reason: str):
        self._data["meta"]["status"] = f"failed: {reason}"
        self._save()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------
    def _save(self):
        try:
            with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, ensure_ascii=False, default=str)
        except Exception as e:
            logger.warning(f"Could not write run_output.json: {e}")


# Global singleton
run_tracker = RunTracker()
