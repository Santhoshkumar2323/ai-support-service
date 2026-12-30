import asyncio
from fastembed import TextEmbedding
from backend.config import ROOT, load_config

FIELDS = "policy_id, rule_code, title, body, rules"
MODES = ("keyword", "semantic", "hybrid")


def fuse(keyword, semantic, constant=60, semantic_weight=1.0):
    merged = {}
    for mode, rows in (("keyword", keyword), ("semantic", semantic)):
        weight = semantic_weight if mode == "semantic" else 1.0
        for rank, row in enumerate(rows, 1):
            item = merged.setdefault(row["policy_id"], row | {"score": 0.0})
            item[f"{mode}_rank"] = rank
            item[f"{mode}_score"] = float(row["score"])
            item["score"] += weight / (constant + rank)
    return sorted(merged.values(), key=lambda r: (-r["score"], r["policy_id"]))


class Retriever:
    def __init__(self, db, config=None):
        config = config or load_config()
        self.db = db
        self.settings = config.retrieval
        self.model_name = config.embeddings.model
        self.candidate_k = self.settings.candidate_k
        self.rrf_constant = self.settings.rrf_constant
        self.semantic_weight = self.settings.semantic_weight
        self.model = TextEmbedding(model_name=self.model_name,
                                    cache_dir=str(ROOT / config.embeddings.cache_path))
        self.lock = asyncio.Lock()

    async def embed(self, query):
        async with self.lock:
            return await asyncio.to_thread(lambda: next(iter(self.model.query_embed(query))))

    async def keyword(self, query, limit):
        return await self.db.query(f"""
            WITH q AS (
                SELECT replace(plainto_tsquery('english', %s)::text,
                               ' & ', ' | ')::tsquery AS terms
            )
            SELECT {FIELDS}, ts_rank_cd(search_document, q.terms) AS score
            FROM policies CROSS JOIN q WHERE search_document @@ q.terms
            ORDER BY score DESC, policy_id LIMIT %s
        """, (query, limit), trace_params=["[redacted]", limit])

    async def semantic(self, query, limit):
        vector = await self.embed(query)
        return await self.db.query(f"""
            SELECT {FIELDS}, 1 - (embedding <=> %s) AS score
            FROM policies ORDER BY embedding <=> %s, policy_id LIMIT %s
        """, (vector, vector, limit), trace_params=["[vector]", "[vector]", limit])

    async def search(self, query, top_k=None, mode=None):
        if not isinstance(query, str) or not query.strip() or len(query) > 4000:
            raise ValueError("Invalid retrieval query")
        top_k = self.settings.top_k if top_k is None else top_k
        mode = self.settings.mode if mode is None else mode
        if type(top_k) is not int or not 1 <= top_k <= 40:
            raise ValueError("Invalid top_k")
        if mode not in MODES:
            raise ValueError("Unknown retrieval mode")
        query = query.strip()
        if mode == "keyword":
            rows = await self.keyword(query, top_k)
        elif mode == "semantic":
            rows = await self.semantic(query, top_k)
        else:
            limit = max(top_k, self.candidate_k)
            lexical = await self.keyword(query, limit)
            semantic = await self.semantic(query, limit)
            rows = fuse(lexical, semantic, self.rrf_constant, self.semantic_weight)
        return [row | {"score": float(row["score"]), "rank": rank}
                for rank, row in enumerate(rows[:top_k], 1)]