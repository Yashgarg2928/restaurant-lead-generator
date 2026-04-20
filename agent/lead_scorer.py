"""
🎯 Lead Scorer — Combines LLM analysis with metadata signals.

Produces a final lead score and priority classification.
"""

from scrapers.base import Restaurant
from utils.logger import logger


class LeadScorer:
    """
    Scores and ranks restaurant leads based on:
    1. LLM relevance analysis
    2. Review metadata (count, rating, recency)
    3. Business signals (has website, phone, etc.)
    """

    def __init__(self, min_relevance_score: int = 30):
        self.min_score = min_relevance_score

    def score(
        self,
        restaurant: Restaurant,
        llm_analysis: dict,
    ) -> dict:
        """
        Calculate final lead score combining LLM + metadata signals.

        Returns:
            dict with: lead_score, priority, breakdown
        """
        # Component 1: LLM relevance score (0-100) — weight: 70%
        llm_score = llm_analysis.get("relevance_score", 0)

        # Component 2: Metadata signals (0-100) — weight: 20%
        metadata_score = self._metadata_score(restaurant)

        # Component 3: Issue severity bonus (0-100) — weight: 10%
        severity_score = self._severity_score(llm_analysis)

        # Weighted final score
        final_score = int(
            llm_score * 0.70
            + metadata_score * 0.20
            + severity_score * 0.10
        )
        final_score = max(0, min(100, final_score))

        # Priority classification
        if final_score >= 70:
            priority = "🔥 Hot"
        elif final_score >= 50:
            priority = "🟡 Warm"
        elif final_score >= self.min_score:
            priority = "🟢 Cool"
        else:
            priority = "⚪ Low"

        return {
            "lead_score": final_score,
            "priority": priority,
            "breakdown": {
                "llm_relevance": llm_score,
                "metadata_signals": metadata_score,
                "severity_bonus": severity_score,
            },
            "is_qualified": final_score >= self.min_score,
        }

    def _metadata_score(self, restaurant: Restaurant) -> int:
        """Score based on restaurant metadata."""
        score = 0

        # More reviews = more data = more confident analysis
        if restaurant.total_reviews >= 500:
            score += 30
        elif restaurant.total_reviews >= 100:
            score += 25
        elif restaurant.total_reviews >= 50:
            score += 20
        elif restaurant.total_reviews >= 20:
            score += 10

        # Lower-rated restaurants with issues are better leads
        if restaurant.rating <= 3.0:
            score += 30
        elif restaurant.rating <= 3.5:
            score += 25
        elif restaurant.rating <= 4.0:
            score += 15
        elif restaurant.rating <= 4.3:
            score += 5

        # Has website = established business = can afford SaaS
        if restaurant.website:
            score += 15

        # Has phone = contactable
        if restaurant.phone:
            score += 15

        # Category relevance
        category = (restaurant.category or "").lower()
        if any(
            kw in category
            for kw in ["restaurant", "dining", "cafe", "bistro", "eatery"]
        ):
            score += 10

        return min(score, 100)

    def _severity_score(self, llm_analysis: dict) -> int:
        """Bonus score based on severity of issues found."""
        issues = llm_analysis.get("matching_issues", [])
        if not issues:
            return 0

        score = 0
        for issue in issues:
            severity = issue.get("severity", "low").lower()
            count = issue.get("count", 1)

            if severity == "high":
                score += 25 * min(count, 3)
            elif severity == "medium":
                score += 15 * min(count, 3)
            else:
                score += 5 * min(count, 3)

        return min(score, 100)

    def rank_leads(
        self, scored_leads: list[dict]
    ) -> list[dict]:
        """Sort leads by score descending."""
        return sorted(
            scored_leads,
            key=lambda x: x.get("lead_score", 0),
            reverse=True,
        )
