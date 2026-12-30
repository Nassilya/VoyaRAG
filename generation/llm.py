from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from generation.prompts import build_messages

BASE_URL = os.environ.get("VOYARAG_LLM_URL", "https://api.deepseek.com")
MODEL = os.environ.get("VOYARAG_LLM_MODEL", "deepseek-flash")
TIMEOUT = 60
PASSAGES = 5
MAX_TOKENS = 700

_CITATION = re.compile(r"\[(\d+)\]")


class LLMError(RuntimeError):
    pass


def available() -> bool:
    return bool(os.environ.get("DEEPSEEK_API_KEY"))


def chat(messages: list[dict]) -> str:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise LLMError("DEEPSEEK_API_KEY non définie")
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": MAX_TOKENS,
        "stream": False,
        "thinking": {"type": "disabled"},
    }
    req = urllib.request.Request(
        f"{BASE_URL.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.load(resp)
        return data["choices"][0]["message"]["content"].strip()
    except urllib.error.HTTPError as err:
        raise LLMError(f"HTTP {err.code} : {err.read().decode('utf-8', 'replace')[:200]}") from err
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as err:
        raise LLMError(repr(err)) from err


def number_passages(hits: list[dict], limit: int = PASSAGES) -> tuple[list[tuple[int, dict]], list[dict]]:
    """Numérote les extraits par page source : deux extraits d'une même page partagent le même numéro."""
    numbers: dict[str, int] = {}
    sources: list[dict] = []
    passages: list[tuple[int, dict]] = []
    for h in hits[:limit]:
        if h["url"] not in numbers:
            numbers[h["url"]] = len(numbers) + 1
            sources.append({"n": numbers[h["url"]], "url": h["url"],
                            "title": f"{h['page_title']} › {h['section'].split(' > ')[-1]}"})
        passages.append((numbers[h["url"]], h))
    return passages, sources


def generate(question: str, hits: list[dict], history: list[dict], place: str | None) -> dict:
    passages, sources = number_passages(hits)
    text = chat(build_messages(question, passages, history, place))
    if not text:
        raise LLMError("réponse vide")
    valid = {s["n"] for s in sources}
    # On retire les citations inventées ; on garde l'ordre d'apparition des numéros valides.
    text = _CITATION.sub(lambda m: m.group(0) if int(m.group(1)) in valid else "", text)
    cited = {int(n) for n in _CITATION.findall(text)}
    return {"answer": text, "sources": [s for s in sources if s["n"] in cited] or sources}
