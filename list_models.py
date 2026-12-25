"""Prints the Gemini models your API key can use for text generation.
Run:  python list_models.py
Reads the key from .streamlit/secrets.toml (or the GEMINI_API_KEY environment variable)."""
import os
import re
from pathlib import Path

key = os.environ.get("GEMINI_API_KEY")
secrets = Path(__file__).parent / ".streamlit" / "secrets.toml"
if not key and secrets.exists():
    m = re.search(r'GEMINI_API_KEY\s*=\s*"([^"]+)"', secrets.read_text(encoding="utf-8"))
    key = m.group(1) if m else None
if not key:
    raise SystemExit("No key found. Put GEMINI_API_KEY in .streamlit/secrets.toml first.")

from google import genai

client = genai.Client(api_key=key)
names = []
for model in client.models.list():
    actions = getattr(model, "supported_actions", None) or []
    if not actions or "generateContent" in actions:
        names.append(model.name.replace("models/", ""))
print("Models you can use (pick a 'flash' one for speed and a free-tier friendly cost):")
for n in sorted(names):
    print("  ", n)
