"""
📊 Review Analyzer — Uses LLM to analyze reviews against the problem statement.

Takes restaurant reviews + generated keywords/criteria and produces:
- Relevance score (0-100)
- Matching issues found
- Key quotes from reviews
- Summary of why this restaurant is a lead
"""

import json
import time

from google import genai

from scrapers.base import Restaurant, Review
from utils.key_manager import key_manager
from utils.rate_limiter import gemini_limiter
from utils.logger import logger


REVIEW_ANALYSIS_SYSTEM_PROMPT = """You are an expert review analyst for a SaaS lead generation system.
Your job is to analyze restaurant reviews to identify if the restaurant has problems 
that the SaaS product can solve.

You must output VALID JSON only — no markdown, no explanation, just the JSON object."""


REVIEW_ANALYSIS_PROMPT = """
Analyze these restaurant reviews to determine if this restaurant is a good lead.

RESTAURANT: {restaurant_name} ({restaurant_rating}★, {restaurant_reviews} reviews)
LOCATION: {restaurant_address}

PROBLEM CATEGORIES TO LOOK FOR:
{problem_categories}

KEYWORDS TO MATCH:
Primary (strong signals): {primary_keywords}
Secondary (weak signals): {secondary_keywords}

REVIEWS TO ANALYZE:
{reviews_text}

Analyze the reviews and output a JSON object:
{{
  "relevance_score": <0-100 integer, how relevant this restaurant is as a lead>,
  "matching_issues": [
    {{
      "category": "<problem category name>",
      "severity": "<high/medium/low>",
      "count": <number of reviews mentioning this>,
      "details": "<brief description of the issue>"
    }}
  ],
  "key_quotes": [
    {{
      "quote": "<exact quote from review>",
      "category": "<which problem this relates to>",
      "author": "<review author name>"
    }}
  ],
  "summary": "<2-3 sentence summary explaining why this restaurant is or isn't a good lead>",
  "recommended_pitch": "<1 sentence on how to pitch the SaaS product to this restaurant based on their specific problems>"
}}

SCORING GUIDE:
- 80-100: Multiple reviews clearly mention the exact problems. Hot lead.
- 60-79: Some reviews mention related problems. Warm lead.
- 40-59: Few indirect mentions. Worth following up.
- 20-39: Minimal relevance. Low priority.
- 0-19: No relevant issues found. Not a lead.

Be strict. Only score high if actual customer complaints match the problem categories.
Do NOT infer problems that aren't explicitly mentioned in reviews.
"""


class ReviewAnalyzer:
    """Analyzes restaurant reviews using LLM to score lead relevance."""

    def __init__(self, model_name: str = "gemini-2.5-flash", temperature: float = 0.2):
        self.model_name = model_name
        self.temperature = temperature

    def analyze_restaurant(
        self,
        restaurant: Restaurant,
        reviews: list[Review],
        analysis: dict,
    ) -> dict:
        """
        Analyze a restaurant's reviews against the problem analysis.

        Args:
            restaurant: The restaurant to analyze
            reviews: List of reviews for this restaurant
            analysis: Output from ProblemAnalyzer.analyze()

        Returns:
            dict with relevance_score, matching_issues, key_quotes, summary
        """
        if not reviews:
            return self._empty_result(restaurant)

        # Format reviews for the prompt
        reviews_text = self._format_reviews(reviews)

        # Format problem categories
        categories = analysis.get("problem_categories", [])
        categories_text = "\n".join(
            f"- {cat['category']}: {cat['description']}"
            for cat in categories
        )

        # Format keywords
        keywords = analysis.get("search_keywords", {})
        primary = ", ".join(keywords.get("primary", [])[:20])
        secondary = ", ".join(keywords.get("secondary", [])[:15])

        prompt = REVIEW_ANALYSIS_PROMPT.format(
            restaurant_name=restaurant.name,
            restaurant_rating=restaurant.rating,
            restaurant_reviews=restaurant.total_reviews,
            restaurant_address=restaurant.address,
            problem_categories=categories_text,
            primary_keywords=primary,
            secondary_keywords=secondary,
            reviews_text=reviews_text,
        )

        response_text = self._call_llm(prompt)

        if not response_text:
            return self._keyword_fallback_analysis(restaurant, reviews, analysis)

        try:
            cleaned = response_text.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1]
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                cleaned = cleaned.strip()

            result = json.loads(cleaned)

            # Ensure required fields
            result.setdefault("relevance_score", 0)
            result.setdefault("matching_issues", [])
            result.setdefault("key_quotes", [])
            result.setdefault("summary", "No analysis available.")
            result.setdefault("recommended_pitch", "")

            return result

        except json.JSONDecodeError:
            logger.debug(f"  ⚠ JSON parse failed for {restaurant.name}, using keyword fallback")
            return self._keyword_fallback_analysis(restaurant, reviews, analysis)

    def analyze_batch(
        self,
        restaurants_reviews: list[tuple[Restaurant, list[Review]]],
        analysis: dict,
    ) -> dict[str, dict]:
        """
        Analyze multiple restaurants. Returns place_id -> analysis result.
        """
        results = {}
        total = len(restaurants_reviews)

        for i, (restaurant, reviews) in enumerate(restaurants_reviews, 1):
            logger.info(
                f"  🔬 Analyzing [{i}/{total}]: {restaurant.name} "
                f"({len(reviews)} reviews)"
            )

            result = self.analyze_restaurant(restaurant, reviews, analysis)
            results[restaurant.place_id or restaurant.name] = result

            score = result.get("relevance_score", 0)
            issues = len(result.get("matching_issues", []))
            priority = "🔥 HOT" if score >= 70 else "🟡 WARM" if score >= 40 else "⚪ LOW"

            logger.info(
                f"    → Score: {score}/100 {priority} | {issues} issues found"
            )

        return results

    def _format_reviews(self, reviews: list[Review], max_chars: int = 6000) -> str:
        """Format reviews into a text block for the prompt."""
        text_parts = []
        total_chars = 0

        for i, review in enumerate(reviews, 1):
            if not review.has_text:
                continue

            review_text = (
                f"[Review {i}] ★{review.rating} by {review.author} ({review.date}):\n"
                f"{review.text}\n"
            )

            if total_chars + len(review_text) > max_chars:
                break

            text_parts.append(review_text)
            total_chars += len(review_text)

        return "\n".join(text_parts) if text_parts else "No reviews with text available."

    def _call_llm(self, prompt: str, max_retries: int = 3) -> str:
        """Call Gemini with key rotation and retry logic."""
        for attempt in range(max_retries):
            api_key = key_manager.get_key("gemini")
            if not api_key:
                logger.error("No Gemini API keys available!")
                return None

            gemini_limiter.wait("review_analyzer")

            try:
                client = genai.Client(api_key=api_key)

                response = client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=genai.types.GenerateContentConfig(
                        system_instruction=REVIEW_ANALYSIS_SYSTEM_PROMPT,
                        temperature=self.temperature,
                        max_output_tokens=2048,
                    ),
                )

                key_manager.mark_used("gemini", api_key)

                if response and response.text:
                    return response.text

            except Exception as e:
                error_str = str(e).lower()
                if "429" in error_str or "quota" in error_str or "rate" in error_str:
                    key_manager.mark_exhausted("gemini", api_key, cooldown_seconds=60)
                    continue
                elif "api_key" in error_str or "invalid" in error_str:
                    key_manager.mark_exhausted("gemini", api_key, cooldown_seconds=86400)
                    continue
                else:
                    logger.error(f"  LLM review analysis error: {e}")
                    if attempt < max_retries - 1:
                        time.sleep(2 ** attempt)
                        continue
                    return None

        return None

    def _keyword_fallback_analysis(
        self, restaurant: Restaurant, reviews: list[Review], analysis: dict
    ) -> dict:
        """
        Fallback: simple keyword matching when LLM is unavailable.
        Not as smart, but ensures the agent still works.
        """
        keywords = analysis.get("search_keywords", {})
        primary = [kw.lower() for kw in keywords.get("primary", [])]
        secondary = [kw.lower() for kw in keywords.get("secondary", [])]

        matches = []
        quotes = []
        score = 0

        for review in reviews:
            if not review.has_text:
                continue

            text_lower = review.text.lower()

            for kw in primary:
                if kw in text_lower:
                    score += 8
                    matches.append(kw)
                    quotes.append({
                        "quote": review.text[:200],
                        "category": "Keyword Match",
                        "author": review.author,
                    })
                    break

            for kw in secondary:
                if kw in text_lower:
                    score += 3
                    matches.append(kw)
                    break

        score = min(score, 100)
        unique_matches = list(set(matches))

        return {
            "relevance_score": score,
            "matching_issues": [
                {
                    "category": "Keyword Matches",
                    "severity": "medium",
                    "count": len(unique_matches),
                    "details": f"Matched keywords: {', '.join(unique_matches[:10])}",
                }
            ] if unique_matches else [],
            "key_quotes": quotes[:5],
            "summary": (
                f"Keyword analysis found {len(unique_matches)} matching terms. "
                f"(LLM was unavailable, this is a basic keyword analysis.)"
            ),
            "recommended_pitch": "",
        }

    def _empty_result(self, restaurant: Restaurant) -> dict:
        return {
            "relevance_score": 0,
            "matching_issues": [],
            "key_quotes": [],
            "summary": f"No reviews available for {restaurant.name}.",
            "recommended_pitch": "",
        }
