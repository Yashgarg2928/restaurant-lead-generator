"""
🔀 Unified LLM Client — Routes calls to Gemini or GitHub Models based on config.

Providers:
  gemini  → Use Gemini only (no fallback)
  github  → Use GitHub Models only (no fallback)
  auto    → Try Gemini first, fall back to GitHub Models if it fails

Usage:
    from utils.llm_client import llm_client
    llm_client.configure(provider="github", gemini_model="gemini-2.0-flash", github_model="openai/gpt-4.1-mini", temperature=0.3)
    response = llm_client.call(system_prompt, user_prompt, max_tokens=4096)
"""

import time

from utils.logger import logger
from utils.key_manager import key_manager
from utils.rate_limiter import gemini_limiter


class LLMClient:
    """
    Single entry point for all LLM calls.
    Configured once by the Orchestrator, used everywhere.
    """

    def __init__(self):
        self.provider = "auto"          # gemini | github | auto
        self.gemini_model = "gemini-2.0-flash"
        self.github_model = "openai/gpt-4.1-mini"
        self.temperature = 0.3
        self._github_client = None      # lazy init

    def configure(
        self,
        provider: str,
        gemini_model: str = "gemini-2.0-flash",
        github_model: str = "openai/gpt-4.1-mini",
        temperature: float = 0.3,
    ):
        self.provider = provider.lower().strip()
        self.gemini_model = gemini_model
        self.github_model = github_model
        self.temperature = temperature
        logger.info(f"🤖 LLM provider: [{self.provider.upper()}]  "
                    f"gemini={self.gemini_model}  github={self.github_model}")

    def call(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 4096,
        temperature: float = None,
    ) -> str | None:
        """
        Call the configured LLM provider and return response text.
        Returns None if all attempts fail.
        """
        temp = temperature if temperature is not None else self.temperature

        if self.provider == "gemini":
            result = self._call_gemini(system_prompt, user_prompt, max_tokens, temp)
            if not result:
                logger.error("Gemini failed and no fallback is configured (provider=gemini).")
            return result

        elif self.provider == "github":
            result = self._call_github(system_prompt, user_prompt, max_tokens, temp)
            if not result:
                logger.error("GitHub Models failed and no fallback is configured (provider=github).")
            return result
        else:  # auto
            result = self._call_gemini(system_prompt, user_prompt, max_tokens, temp)
            if not result:
                logger.warning("⚠ Gemini unavailable, switching to GitHub Models fallback...")
                result = self._call_github(system_prompt, user_prompt, max_tokens, temp)
            if not result:
                logger.error("All LLM providers failed.")
            return result

    # ----------------------------------------------------------------
    # Gemini
    # ----------------------------------------------------------------
    def _call_gemini(
        self, system_prompt: str, user_prompt: str, max_tokens: int, temperature: float,
        max_retries: int = 3,
    ) -> str | None:
        try:
            from google import genai
        except ImportError:
            logger.error("google-genai not installed.")
            return None

        for attempt in range(max_retries):
            api_key = key_manager.get_key("gemini")
            if not api_key:
                logger.error("No Gemini API keys available!")
                return None

            gemini_limiter.wait("llm_client")

            try:
                client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model=self.gemini_model,
                    contents=user_prompt,
                    config=genai.types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=temperature,
                        max_output_tokens=max_tokens,
                    ),
                )
                key_manager.mark_used("gemini", api_key)

                if response and response.text:
                    logger.info(f"  ✓ Gemini ({self.gemini_model}) responded")
                    return response.text

            except Exception as e:
                error_str = str(e).lower()
                if "429" in str(e) or "quota" in error_str or "rate" in error_str:
                    key_manager.mark_exhausted("gemini", api_key, cooldown_seconds=60)
                    logger.warning(f"  Gemini rate limited, trying next key... (attempt {attempt + 1})")
                    continue
                elif "503" in str(e) or "unavailable" in error_str or "overloaded" in error_str:
                    wait = 2 ** attempt
                    logger.warning(f"  Gemini 503 overloaded, retrying in {wait}s... (attempt {attempt + 1})")
                    time.sleep(wait)
                    continue
                elif "api_key" in error_str or "invalid" in error_str:
                    key_manager.mark_exhausted("gemini", api_key, cooldown_seconds=86400)
                    logger.error(f"  Gemini key invalid: {api_key[:8]}...")
                    continue
                else:
                    logger.error(f"  Gemini error: {e}")
                    if attempt < max_retries - 1:
                        time.sleep(2 ** attempt)
                        continue
                    return None

        return None

    # ----------------------------------------------------------------
    # GitHub Models
    # ----------------------------------------------------------------
    def _get_github_client(self):
        if self._github_client is None:
            import os
            from azure.ai.inference import ChatCompletionsClient
            from azure.core.credentials import AzureKeyCredential
            token = os.getenv("GITHUB_TOKEN")
            if not token:
                logger.error("GITHUB_TOKEN not set in .env")
                return None
            self._github_client = ChatCompletionsClient(
                endpoint="https://models.github.ai/inference",
                credential=AzureKeyCredential(token),
            )
        return self._github_client

    def _call_github(
        self, system_prompt: str, user_prompt: str, max_tokens: int, temperature: float,
        max_retries: int = 3,
    ) -> str | None:
        try:
            from azure.ai.inference.models import SystemMessage, UserMessage
        except ImportError:
            logger.error("azure-ai-inference not installed. Run: pip install azure-ai-inference")
            return None

        client = self._get_github_client()
        if not client:
            return None

        for attempt in range(max_retries):
            try:
                response = client.complete(
                    messages=[
                        SystemMessage(system_prompt),
                        UserMessage(user_prompt),
                    ],
                    model=self.github_model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                text = response.choices[0].message.content
                if text:
                    logger.info(f"  ✓ GitHub Models ({self.github_model}) responded")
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
                elif "401" in str(e) or "unauthorized" in error_str:
                    logger.error("  GitHub Models: invalid or expired GITHUB_TOKEN.")
                    return None
                else:
                    logger.error(f"  GitHub Models error: {e}")
                    if attempt < max_retries - 1:
                        time.sleep(2 ** attempt)
                        continue
                    return None

        return None


# Global singleton — configured by Orchestrator at startup
llm_client = LLMClient()
