#!/usr/bin/env python3
"""
Quick Gemini API key tester.
Tests all keys in your .env file and shows which ones work.

Usage:
    python test_gemini.py
    python test_gemini.py --key AIzaSy...   # test a specific key
"""

import os
import sys
import argparse
import time

from dotenv import load_dotenv

load_dotenv()

try:
    from google import genai
except ImportError:
    print("❌ google-genai not installed. Run: pip install google-genai")
    sys.exit(1)

try:
    from rich.console import Console
    from rich.table import Table
    console = Console()
    USE_RICH = True
except ImportError:
    USE_RICH = False


def test_key(api_key: str, model: str = "gemini-2.5-flash") -> dict:
    """
    Test a single Gemini API key.
    Returns a dict with: status, latency_ms, response_preview, error
    """
    result = {
        "key_masked": f"{api_key[:8]}...{api_key[-4:]}",
        "status": None,
        "latency_ms": None,
        "response_preview": None,
        "error": None,
    }

    try:
        client = genai.Client(api_key=api_key)

        start = time.time()
        response = client.models.generate_content(
            model=model,
            contents="Reply with exactly: OK",
            config=genai.types.GenerateContentConfig(
                temperature=0,
                max_output_tokens=10,
            ),
        )
        elapsed_ms = int((time.time() - start) * 1000)

        if response and response.text:
            result["status"] = "✅ WORKING"
            result["latency_ms"] = elapsed_ms
            result["response_preview"] = response.text.strip()[:50]
        else:
            result["status"] = "⚠️  NO RESPONSE"
            result["latency_ms"] = elapsed_ms

    except Exception as e:
        error_str = str(e)
        error_lower = error_str.lower()

        if "429" in error_str or "quota" in error_lower or "rate" in error_lower:
            result["status"] = "🔴 RATE LIMITED"
        elif "503" in error_str or "unavailable" in error_lower or "overloaded" in error_lower:
            result["status"] = "🟡 SERVER OVERLOADED (temporary)"
        elif "api_key" in error_lower or "invalid" in error_lower or "401" in error_str:
            result["status"] = "❌ INVALID KEY"
        elif "403" in error_str or "permission" in error_lower:
            result["status"] = "❌ PERMISSION DENIED"
        else:
            result["status"] = "❌ ERROR"

        # Show a clean short error message
        result["error"] = error_str.split("\n")[0][:120]

    return result


def main():
    parser = argparse.ArgumentParser(description="Test Gemini API keys")
    parser.add_argument("--key", type=str, help="Test a specific key instead of .env keys")
    parser.add_argument("--model", type=str, default="gemini-2.5-flash", help="Model to test with")
    args = parser.parse_args()

    print()

    # Collect keys to test
    if args.key:
        keys = [args.key.strip()]
    else:
        raw = os.getenv("GEMINI_API_KEYS", "")
        if not raw or raw == "key1_here,key2_here,key3_here":
            print("❌ No GEMINI_API_KEYS found in .env file.")
            sys.exit(1)
        keys = [k.strip() for k in raw.split(",") if k.strip()]

    print(f"Testing {len(keys)} Gemini key(s) with model: {args.model}\n")

    results = []
    for i, key in enumerate(keys, 1):
        masked = f"{key[:8]}...{key[-4:]}"
        print(f"  [{i}/{len(keys)}] Testing {masked} ...", end="", flush=True)
        result = test_key(key, model=args.model)
        results.append(result)
        print(f" {result['status']}")

    print()

    # Summary table
    if USE_RICH:
        table = Table(title="Gemini Key Test Results", show_header=True, border_style="cyan")
        table.add_column("#", style="dim", width=3)
        table.add_column("Key", style="cyan")
        table.add_column("Status", min_width=28)
        table.add_column("Latency", justify="right", width=10)
        table.add_column("Response / Error", max_width=50)

        for i, r in enumerate(results, 1):
            latency = f"{r['latency_ms']}ms" if r["latency_ms"] else "—"
            detail = r["response_preview"] or r["error"] or "—"
            table.add_row(str(i), r["key_masked"], r["status"], latency, detail)

        console.print(table)
    else:
        # Plain text fallback
        print(f"{'#':<4} {'Key':<20} {'Status':<30} {'Latency':<10} Detail")
        print("-" * 90)
        for i, r in enumerate(results, 1):
            latency = f"{r['latency_ms']}ms" if r["latency_ms"] else "—"
            detail = r["response_preview"] or r["error"] or "—"
            print(f"{i:<4} {r['key_masked']:<20} {r['status']:<30} {latency:<10} {detail[:50]}")

    # Final verdict
    working = [r for r in results if "WORKING" in r["status"]]
    print(f"\n{len(working)}/{len(results)} keys working.\n")

    if not working:
        print("⚠️  No working keys found. Check your .env file or try again if it was a 503.")
        sys.exit(1)


if __name__ == "__main__":
    main()
