import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from retrieval.lexical import Lexicon, edit_distance, stem, terms
from retrieval.search import expand

LEX = Lexicon(
    df={"marseille": 900, "toulouse": 800, "calanque": 27, "bordeaux": 700, "musee": 5000, "voir": 9000, "louvre": 124},
    postings={"calanque": [3, 8], "louvre": [5], "gaudi": [7]},
)


def test_stem_and_terms():
    assert stem("calanques") == "calanque"
    assert stem("prix") == "prix"
    assert terms("Les Musées de l'île") == ["musee"]


def test_edit_distance():
    assert edit_distance("callanque", "calanque") == 1
    assert edit_distance("marseile", "marseille") == 1
    assert edit_distance("abc", "abc") == 0


def test_correct_typos_keeps_case_and_plural():
    assert LEX.correct("Que voir à Marseile ?") == "Que voir à Marseille ?"
    assert LEX.correct("et les callanques ?") == "et les calanques ?"
    assert LEX.correct("restaurants à Toulous") == "restaurants à Toulouse"
    assert LEX.correct("Musées à Paris") == "Musées à Paris"


def test_rare_words_and_ids():
    assert LEX.rare("Les calanques et le Louvre") == ["calanque", "louvre"]
    assert LEX.rare("Que voir ?") == []
    assert LEX.ids(["calanque", "louvre"]) == [3, 5, 8]


def test_expand_adds_sections():
    assert expand("Musées à Paris") == "Musées à Paris (Voir)"
    assert expand("Hôtel pas cher à Bordeaux") == "Hôtel pas cher à Bordeaux (Se loger, Bon marché)"
    assert expand("Que voir près de Marseille ?") == "Que voir près de Marseille ? (Aux environs)"
    assert expand("Hôtel près de la gare") == "Hôtel près de la gare (Se loger)"
    assert expand("Quelle monnaie au Vietnam ?") == "Quelle monnaie au Vietnam ? (Acheter > Argent)"
    assert expand("azerty") == "azerty"
