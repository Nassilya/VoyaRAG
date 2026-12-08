from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from retrieval.embeddings import embed_queries
from retrieval.geo import Gazetteer, Place, normalize
from retrieval.index import COLLECTION, INDEX, QDRANT_URL
from retrieval.lexical import Lexicon, terms

FIELDS = ("chunk_id", "text", "page_title", "section", "url", "breadcrumb", "page_type", "listing_ids")

QUERY_SECTIONS = {
    "Voir": ("musee", "monument", "visiter", "visite", "eglise", "cathedrale", "chateau", "patrimoine",
             "exposition", "architecture"),
    "Faire": ("activite", "loisir", "randonnee", "plage", "baignade", "sport", "plongee", "ski"),
    "Manger": ("manger", "restaurant", "resto", "cuisine", "gastronomie", "specialite", "diner", "dejeuner"),
    "Boire un verre / Sortir": ("sortir", "sortie", "soiree", "boire", "nocturne", "discotheque", "concert"),
    "Se loger": ("dormir", "hotel", "hebergement", "logement", "loger", "auberge", "camping"),
    "Acheter": ("acheter", "shopping", "magasin", "souvenir", "boutique"),
    "Circuler": ("circuler", "deplacer", "transport", "metro", "tramway", "velo"),
    "Aller": ("aeroport", "avion"),
    "Sécurité": ("danger", "dangereux", "securite", "risque", "arnaque"),
    "Formalités": ("visa", "passeport", "douane", "formalite"),
    "Acheter > Argent": ("monnaie", "devise", "argent", "distributeur", "pourboire", "liquide", "espece", "banque"),
    "Aux environs": ("environ", "alentour", "excursion", "proximite", "autour"),
    "Gérer le quotidien": ("electricite", "prise", "laverie", "toilette", "poste"),
    "Climat": ("climat", "meteo", "saison", "temperature", "periode"),
    "Santé": ("sante", "medecin", "hopital", "pharmacie", "vaccin", "vaccination", "maladie", "paludisme"),
    "Luxe": ("luxe", "luxueux"),
}
BUDGET = ("pas cher", "bon marche", "petit budget", "economique")


def expand(question: str) -> str:
    words = set(terms(question))
    labels = [label for label, keys in QUERY_SECTIONS.items() if words & set(keys)]
    norm = normalize(question)
    if any(b in norm for b in BUDGET):
        labels.append("Bon marché")
    if not labels and "pres de" in norm:
        labels.append("Aux environs")
    return f"{question} ({', '.join(labels)})" if labels else question


class Retriever:
    def __init__(self, model: str = "bge-m3", index_dir: Path = INDEX,
                 expand: bool = True, hybrid: bool = True, correct: bool = True):
        from qdrant_client import QdrantClient

        self.model = model
        self.client = QdrantClient(url=QDRANT_URL, timeout=60)
        self.gazetteer = Gazetteer.load(index_dir / "gazetteer.json")
        self.lexicon = Lexicon.load(index_dir / "lexicon.json")
        self.expand, self.hybrid, self.correct = expand, hybrid, correct

    def find_places(self, question: str) -> list[Place]:
        return self.gazetteer.find(self.lexicon.correct(question) if self.correct else question)

    def search(self, question: str, k: int = 5, place: str | None = "auto",
               near: str | tuple[float, float] | None = None, radius_km: float = 20) -> dict:
        text = self.lexicon.correct(question) if self.correct else question
        places = self._places(text, place)
        center = self._center(near)
        query = expand(text) if self.expand else text
        vector = embed_queries([query], self.model)[0].tolist()

        titles = [p.title for p in places]
        flt = self._filter(titles, center, radius_km)
        hits = self._query(vector, k, flt)
        fallback = bool(flt) and not hits
        if fallback:
            hits = self._query(vector, k, None)

        rare = self.lexicon.rare(text) if self.hybrid else []
        lexical = []
        if rare:
            ids = self.lexicon.ids(rare)
            lexical = self._query(vector, k, self._filter([] if fallback else titles, center, radius_km, ids))
        lexical_ids = {h.id for h in lexical}
        merged = lexical + [h for h in hits if h.id not in lexical_ids]

        return {
            "question": question,
            "query": query,
            "places": titles,
            "rare": rare,
            "near": center,
            "fallback": fallback,
            "results": [{**{f: h.payload.get(f) for f in FIELDS}, "score": round(h.score, 4),
                         "lexical": h.id in lexical_ids} for h in merged[:k]],
        }

    def _places(self, question: str, place: str | None) -> list[Place]:
        if place is None:
            return []
        if place == "auto":
            return self.gazetteer.find(question)
        found = self.gazetteer.find(place)
        return found or [Place(place, place, None, None)]

    def _center(self, near) -> tuple[float, float] | None:
        if near is None or isinstance(near, tuple):
            return near
        for p in self.gazetteer.find(near):
            if p.latitude is not None:
                return (p.latitude, p.longitude)
        raise ValueError(f"Coordonnées introuvables pour « {near} »")

    @staticmethod
    def _filter(titles: list[str], center, radius_km: float, ids: list[int] | None = None):
        from qdrant_client import models

        must = []
        if titles:
            must.append(models.FieldCondition(key="breadcrumb", match=models.MatchAny(any=titles)))
        if center:
            must.append(models.FieldCondition(key="location", geo_radius=models.GeoRadius(
                center=models.GeoPoint(lat=center[0], lon=center[1]), radius=radius_km * 1000)))
        if ids:
            must.append(models.HasIdCondition(has_id=ids))
        return models.Filter(must=must) if must else None

    def _query(self, vector, k, flt):
        return self.client.query_points(COLLECTION, query=vector, query_filter=flt,
                                        limit=k, with_payload=True).points


_DEFAULT: Retriever | None = None


def search(question: str, k: int = 5, **kwargs) -> dict:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Retriever()
    return _DEFAULT.search(question, k, **kwargs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="+")
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--no-filter", action="store_true")
    ap.add_argument("--no-expand", action="store_true")
    ap.add_argument("--no-hybrid", action="store_true")
    ap.add_argument("--no-correct", action="store_true")
    ap.add_argument("--near", default=None)
    ap.add_argument("--radius", type=float, default=20)
    args = ap.parse_args()

    retriever = Retriever(args.model, expand=not args.no_expand, hybrid=not args.no_hybrid,
                          correct=not args.no_correct)
    for q in args.question:
        res = retriever.search(q, args.k, place=None if args.no_filter else "auto",
                               near=args.near, radius_km=args.radius)
        print(f"\n### {q}\n    recherche : {res['query']}\n    lieux détectés : {res['places'] or 'aucun'}"
              + (f" | mots rares : {res['rare']}" if res["rare"] else "")
              + (f" | près de {res['near']}" if res["near"] else "")
              + (" | aucun résultat filtré, recherche sans filtre" if res["fallback"] else ""))
        for i, r in enumerate(res["results"], 1):
            body = r["text"].split("\n", 1)[-1][:90].replace("\n", " | ")
            mark = "*" if r["lexical"] else " "
            print(f"  {i}.{mark}{r['score']:.3f}  {r['page_title']} > {r['section']}  :: {body}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
