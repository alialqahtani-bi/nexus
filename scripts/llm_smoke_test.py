"""NEXUS - check that the Gemini API key works. Never prints the key."""
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

MODEL = os.environ.get("NEXUS_LLM_MODEL", "gemini-flash-latest")


def main():
    if not os.environ.get("GEMINI_API_KEY"):
        print("FAIL: GEMINI_API_KEY is missing from .env")
        return 1
    client = genai.Client()
    print("Model:", MODEL)
    start = time.perf_counter()
    response = client.models.generate_content(
        model=MODEL,
        contents="Reply with exactly these two words and nothing else: NEXUS OK",
    )
    ms = (time.perf_counter() - start) * 1000
    text = (response.text or "").strip()
    usage = response.usage_metadata
    print("Reply:", text)
    print("Time: %.0f ms" % ms)
    if usage is not None:
        print("Tokens in/out:", usage.prompt_token_count, "/", usage.candidates_token_count)
    ok = "NEXUS OK" in text.upper()
    print("LLM CONNECTION OK" if ok else "UNEXPECTED REPLY")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())