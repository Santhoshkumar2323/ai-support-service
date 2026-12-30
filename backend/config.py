from pathlib import Path
import yaml
from backend.config_models import (
    Settings, Text, PositiveInt, PositiveFloat, TopK,
    DatabaseSettings, EmbeddingSettings, RetrievalSettings,
    LLMSettings, AgentSettings, BenchmarkSettings, ToolSettings,
    APISettings, StreamingSettings,
)

ROOT = Path(__file__).resolve().parents[1]

class AppConfig(Settings):
    database: DatabaseSettings
    embeddings: EmbeddingSettings
    retrieval: RetrievalSettings
    llm: LLMSettings
    agent: AgentSettings
    benchmarks: BenchmarkSettings
    tools: ToolSettings
    api: APISettings
    streaming: StreamingSettings


def load_config(path: Path = ROOT / 'config.yaml') -> AppConfig:
    with path.open(encoding='utf-8') as file:
        return AppConfig.model_validate(yaml.safe_load(file))