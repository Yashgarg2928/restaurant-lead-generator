"""
🧠 Problem Analyzer — The "brain" that makes the agent dynamic.

Takes a free-form problem statement and uses an LLM to generate:
1. Search keywords for finding relevant reviews
2. Scoring criteria for evaluating leads
3. Optimized search queries for Google Maps

Change the problem statement → the entire agent adapts automatically.
"""

import json

from utils.llm_client import llm_client
from utils.logger import logger


ANALYZER_SYSTEM_PROMPT = """You are an expert lead generation strategist. 
Your job is to analyze a business problem statement and extract structured 
information that will be used to find potential customers through their 
online reviews.

You must output VALID JSON only — no markdown, no explanation, just the JSON object."""

ANALYZER_USER_PROMPT = """
Analyze this SaaS product problem statement and generate a lead generation strategy.

PROBLEM STATEMENT:
{problem_statement}

TARGET CITY: {city}

Generate a JSON object with exactly these keys:

{{
  "search_keywords": {{
    "primary": ["list of 10-15 primary keywords/phrases that customers would use when complaining about these problems in reviews"],
    "secondary": ["list of 10-15 secondary/related keywords that indirectly signal these problems"],
    "negative": ["list of 5-10 keywords that indicate a review is NOT relevant, like praise words"]
  }},
  "scoring_criteria": [
    {{
      "criterion": "name of the criterion",
      "description": "what to look for",
      "weight": 0.0-1.0,
      "example_phrases": ["example review phrases that match this"]
    }}
  ],
  "search_queries": [
    "optimized Google Maps search queries for finding restaurants in the target city that might have these problems"
  ],
  "problem_categories": [
    {{
      "category": "category name",
      "description": "what this category covers",
      "keywords": ["specific keywords for this category"]
    }}
  ]
}}

Be very specific with keywords. Think about how actual customers write reviews — 
they use informal language, slang, and emotional expressions. Include variations 
like typos, abbreviations, and different phrasings.
"""


class ProblemAnalyzer:
    """Uses LLM to analyze the problem statement and generate dynamic keywords and strategy."""

    def __init__(self):
        self._cached_analysis = None

    def analyze(self, problem_statement: str, city: str) -> dict:
        """
        Analyze the problem statement and return structured strategy.
        Returns dict with: search_keywords, scoring_criteria, search_queries, problem_categories
        """
        if self._cached_analysis:
            logger.info("📋 Using cached problem analysis")
            return self._cached_analysis

        logger.info("🧠 Analyzing problem statement with LLM...")

        prompt = ANALYZER_USER_PROMPT.format(
            problem_statement=problem_statement, city=city
        )

        response_text = llm_client.call(
            ANALYZER_SYSTEM_PROMPT, prompt, max_tokens=4096
        )

        if not response_text:
            logger.error("All LLM providers failed, using hardcoded fallback keywords.")
            return self._get_fallback_analysis(city)

        try:
            cleaned = response_text.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1]
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                cleaned = cleaned.strip()

            analysis = json.loads(cleaned)
            self._cached_analysis = analysis

            kw_count = len(analysis.get("search_keywords", {}).get("primary", []))
            criteria_count = len(analysis.get("scoring_criteria", []))
            cat_count = len(analysis.get("problem_categories", []))
            logger.info(
                f"  ✓ Generated: {kw_count} primary keywords, "
                f"{criteria_count} scoring criteria, {cat_count} categories"
            )
            return analysis

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response as JSON: {e}")
            logger.debug(f"Raw response: {response_text[:500]}")
            return self._get_fallback_analysis(city)

    def _get_fallback_analysis(self, city: str) -> dict:
        """Hardcoded fallback if all LLM providers fail."""
        logger.warning("⚠ Using fallback analysis (all LLM providers unavailable)")
        return {
            "search_keywords": {
                "primary": [
                    "dirty menu", "torn menu", "old menu", "sticky menu",
                    "bad menu", "menu was filthy", "gross menu", "damaged menu",
                    "waited long", "no waiter", "ignored us", "nobody came",
                    "rude waiter", "rude staff", "bad service", "slow service",
                    "no one attended", "waited for menu", "long wait",
                    "menu not readable", "confusing menu", "too many pages",
                    "waiter didn't know", "no knowledge", "couldn't explain",
                ],
                "secondary": [
                    "poor hygiene", "unclean", "needed attention",
                    "frustrated", "disappointed", "waste of time",
                    "never coming back", "staff attitude", "unprofessional",
                    "website down", "website slow", "online menu broken",
                    "QR code didn't work", "digital menu",
                ],
                "negative": [
                    "excellent service", "amazing food", "perfect",
                    "wonderful staff", "great experience", "highly recommend",
                    "best restaurant", "love this place",
                ],
            },
            "scoring_criteria": [
                {"criterion": "Menu Quality Issues", "description": "Complaints about physical menu condition", "weight": 0.3, "example_phrases": ["dirty menu", "torn menu"]},
                {"criterion": "Service Wait Time", "description": "Complaints about waiting for service/menu", "weight": 0.25, "example_phrases": ["waited long", "no waiter came"]},
                {"criterion": "Staff Behavior", "description": "Complaints about rude or unknowledgeable staff", "weight": 0.25, "example_phrases": ["rude waiter", "didn't know the menu"]},
                {"criterion": "Digital Menu Issues", "description": "Complaints about website or digital menu", "weight": 0.2, "example_phrases": ["bad website", "QR code broken"]},
            ],
            "search_queries": [
                f"restaurants in {city}",
                f"popular restaurants in {city}",
                f"family restaurants in {city}",
            ],
            "problem_categories": [
                {"category": "Menu Issues", "description": "Physical and digital menu problems", "keywords": ["dirty menu", "bad menu", "torn menu", "confusing menu"]},
                {"category": "Service Issues", "description": "Wait time and staff behavior", "keywords": ["waited long", "rude waiter", "no service"]},
            ],
        }
