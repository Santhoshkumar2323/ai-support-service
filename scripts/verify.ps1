param([string]$Target = "all")

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$python = ".\.venv\Scripts\python.exe"

function Test-Environment {
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) {
        throw "Dependency verification failed"
    }

    & $python -c "from backend.config import load_config; load_config(); print('YAML configuration valid')"
    if ($LASTEXITCODE -ne 0) {
        throw "Configuration verification failed"
    }
}

function Test-Database {
@'
import os
import psycopg
from dotenv import load_dotenv
from backend.config import ROOT

load_dotenv(ROOT / ".env")

with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    version = conn.execute("SHOW server_version_num").fetchone()[0]
    assert 170000 <= int(version) < 180000, version

    extension = conn.execute(
        "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
    ).fetchone()
    assert extension is not None

    distances = conn.execute("""
        SELECT '[1,0,0]'::vector <=> '[1,0,0]'::vector,
               '[1,0,0]'::vector <=> '[0,1,0]'::vector,
               '[1,0,0]'::vector <=> '[-1,0,0]'::vector
    """).fetchone()

    assert distances == (0.0, 1.0, 2.0), distances

    print("PostgreSQL:", version)
    print("pgvector:", extension[0])
    print("Cosine distances:", distances)
'@ | & $python -

    if ($LASTEXITCODE -ne 0) {
        throw "Database verification failed"
    }
}

function Test-Groq {
@'
import os
from dotenv import load_dotenv
from groq import Groq
from backend.config import ROOT, load_config

load_dotenv(ROOT / ".env")
config = load_config()

with Groq(api_key=os.environ["GROQ_API_KEY"]) as client:
    models = {model.id for model in client.models.list().data}
    selected = config.llm.model

    assert selected in models, selected
    print("Groq model available:", selected)
'@ | & $python -

    if ($LASTEXITCODE -ne 0) {
        throw "Groq verification failed"
    }
}

function Test-Embeddings {
@'
import numpy as np
from fastembed import TextEmbedding
from backend.config import ROOT, load_config

settings = load_config().embeddings

model = TextEmbedding(
    model_name=settings.model,
    cache_dir=str(ROOT / settings.cache_path)
)

texts = [
    "Customer was charged twice for an order",
    "Duplicate payment for a purchase",
    "The weather is sunny today"
]

vectors = np.array(list(model.embed(texts)))

assert vectors.shape == (3, 384), vectors.shape
assert np.isfinite(vectors).all()

norms = np.linalg.norm(vectors, axis=1)
assert np.all(norms > 0)

normalized = vectors / norms[:, None]

related = float(normalized[0] @ normalized[1])
unrelated = float(normalized[0] @ normalized[2])

assert related > unrelated, (related, unrelated)

print("Embedding model:", settings.model)
print("Embedding shape:", vectors.shape)
print("Related similarity:", round(related, 4))
print("Unrelated similarity:", round(unrelated, 4))
'@ | & $python -

    if ($LASTEXITCODE -ne 0) {
        throw "Embedding verification failed"
    }
}

switch ($Target) {
    "environment" { Test-Environment }
    "database" { Test-Database }
    "groq" { Test-Groq }
    "embeddings" { Test-Embeddings }
    "all" {
        Test-Environment
        Test-Database
        Test-Groq
        Test-Embeddings
    }
    default { throw "Unknown target: $Target" }
}