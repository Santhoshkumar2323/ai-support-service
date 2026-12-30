import csv
import json
import os
from datetime import datetime
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from pgvector.psycopg import register_vector
from dotenv import load_dotenv
from fastembed import TextEmbedding
from backend.config import ROOT, load_config

DATA = ROOT / "data"
TABLES = ("customers", "products", "orders", "payments")


def read_csv(table):
    with (DATA / f"{table}.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        for key, value in row.items():
            if key.endswith("_paise") or key.endswith("_days"):
                row[key] = int(value)
            elif key.endswith("_at"):
                row[key] = datetime.fromisoformat(value) if value else None
    return rows


def upsert(conn, table, rows):
    if not rows:
        raise ValueError(f"Empty dataset: {table}")
    columns = list(rows[0])
    identifiers = [sql.Identifier(key) for key in columns]
    updates = [sql.SQL("{} = EXCLUDED.{}").format(key, key) for key in identifiers[1:]]
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) DO UPDATE SET {}").format(
        sql.Identifier(table),
        sql.SQL(", ").join(identifiers),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
        identifiers[0],
        sql.SQL(", ").join(updates),
    )
    with conn.cursor() as cursor:
        cursor.executemany(query, [tuple(row[key] for key in columns) for row in rows])


def seed():
    load_dotenv(ROOT / ".env")
    settings = load_config().embeddings
    datasets = {table: read_csv(table) for table in TABLES}
    policies = json.loads((DATA / "policies.json").read_text(encoding="utf-8"))
    model = TextEmbedding(model_name=settings.model,
                          cache_dir=str(ROOT / settings.cache_path))
    texts = [f"{p['title']}. {p['body']}" for p in policies]
    embeddings = list(model.embed(texts, batch_size=16))
    if len(embeddings) != len(policies):
        raise ValueError("Policy embedding count mismatch")
    for policy, embedding in zip(policies, embeddings):
        policy["rules"] = Jsonb(policy["rules"])
        policy["embedding"] = embedding
    datasets["policies"] = policies
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        register_vector(conn)
        for table, rows in datasets.items():
            upsert(conn, table, rows)
    for table, rows in datasets.items():
        print(f"{table}: {len(rows)} records seeded")


if __name__ == "__main__":
    seed()