from __future__ import annotations

from generation import llm
from generation.prompts import SYSTEM_PROMPT, build_messages


def hit(title: str, section: str = "Voir", url: str | None = None) -> dict:
    return {"page_title": title, "section": section, "url": url or f"https://fr.wikivoyage.org/wiki/{title}",
            "text": f"{title} > {section}\nContenu de {title}."}


def test_passages_of_same_page_share_a_number():
    hits = [hit("Lyon"), hit("Marseille"), hit("Lyon", "Manger", "https://fr.wikivoyage.org/wiki/Lyon")]
    passages, sources = llm.number_passages(hits)
    assert [n for n, _ in passages] == [1, 2, 1]
    assert [s["n"] for s in sources] == [1, 2]


def test_generate_drops_invented_citations_and_keeps_cited_sources(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda messages: "Voyez **Fourvière** [1]. Autre chose [7].")
    out = llm.generate("Que voir ?", [hit("Lyon"), hit("Marseille")], [], "Lyon")
    assert "[7]" not in out["answer"]
    assert [s["n"] for s in out["sources"]] == [1]


def test_generate_without_citation_returns_all_sources(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda messages: "Je ne sais pas.")
    out = llm.generate("Que voir ?", [hit("Lyon"), hit("Marseille")], [], None)
    assert [s["n"] for s in out["sources"]] == [1, 2]


def test_provider_selection(monkeypatch):
    for var in ("GEMINI_API_KEY", "DEEPSEEK_API_KEY", "VOYARAG_LLM_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    assert not llm.available()
    monkeypatch.setenv("DEEPSEEK_API_KEY", "d")
    assert llm.provider()[0]["model"] == "deepseek-flash"
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert llm.provider()[0]["model"] == "gemini-helium"
    monkeypatch.setenv("VOYARAG_LLM_PROVIDER", "deepseek")
    assert llm.provider()[1] == "d"


def test_messages_contain_numbered_passages_and_clean_history():
    passages, _ = llm.number_passages([hit("Lyon")])
    history = [{"question": "Que voir ?", "answer": "Fourvière [1][2] est incontournable [3]."}]
    messages = build_messages("Et pour manger ?", passages, history, "Lyon")
    assert messages[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert messages[2]["content"] == "Fourvière est incontournable."
    assert "[1] Lyon › Voir\nContenu de Lyon." in messages[-1]["content"]
    assert "Et pour manger ?" in messages[-1]["content"]
