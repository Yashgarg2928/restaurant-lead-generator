"""
🐙 GitHub Models LLM Client — Fallback when Gemini is unavailable.

Uses GitHub Marketplace Models via Azure AI Inference SDK.
Free with a GitHub account (rate limits apply).

Supported models: https://github.com/marketplace/models
Default: openai/gpt-4.1-mini  (fast, free, good quality)
"""

import os
import time

from utils.logger import logger


GITHUB_ENDPOINT = "https://models.github.ai/inference"
DEFAULT_MODEL = "openai/gpt-4.1-mini"


class GitHubLLMClient:
    """
    Thin wrapper around GitHub Models (Azure AI Inference).
    Provides the same interface as the Gemini calls in this project:
        call(system_prompt, user_prompt) -> str | None
    """

    def __init__(self, model: str = None):
        self.model = model or os.getenv("GITHUB_LLM_MODEL", DEFAULT_MODEL)
        self._token = os.getenv("GITHUB_TOKEN")
        self._client = None

    def _get_client(self):
        if not self._token:
            logger.error("GITHUB_TOKEN not set in .env — cannot use GitHub Models fallback.")
            return None
        if self._client is None:
            try:
                from azure.ai.inference import ChatCompletionsClient
                from azure.core.credentials import AzureKeyCredential
            except ImportError:
                logger.error("azure-ai-inference not installed. Run: pip install azure-ai-inference")
                return None
            self._client = ChatCompletionsClient(
                endpoint=GITHUB_ENDPOINT,
                credential=AzureKeyCredential(self._token),
            )
        return self._client

    def call(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        max_retries: int = 3,
    ) -> str | None:
        client = self._get_client()
        if not client:
            return None

        try:
            from azure.ai.inference.models import SystemMessage, UserMessage
        except ImportError:
            return None

        for attempt in range(max_retries):
            try:
                response = client.complete(
                    messages=[
                        SystemMessage(system_prompt),
                        UserMessage(user_prompt),
                    ],
                    model=self.model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )

                text = response.choices[0].message.content
                if text:
                    logger.info(f"  ✓ GitHub Models ({self.model}) responded successfully")
                    return text

            except Exception as e:
                error_str = str(e).lower()

                if "429" in str(e) or "rate" in error_str or "quota" in error_str:
                    wait = 2 ** attempt
                    logger.warning(f"  GitHub Models rate limited, retrying in {wait}s... (attempt {attempt + 1})")
                    time.sleep(wait)
                    continue
                elif "503" in str(e) or "unavailable" in error_str:
                    wait = 2 ** attempt
                    logger.warning(f"  GitHub Models unavailable, retrying in {wait}s... (attempt {attempt + 1})")
                    time.sleep(wait)
                    continue
                elif "401" in str(e) or "unauthorized" in error_str or "token" in error_str:
                    logger.error("  GitHub Models: invalid or expired GITHUB_TOKEN.")
                    return None
                else:
                    logger.error(f"  GitHub Models error: {e}")
                    if attempt < max_retries - 1:
                        time.sleep(2 ** attempt)
                        continue
                    return None

        return None


# Global instance
github_llm = GitHubLLMClient()
