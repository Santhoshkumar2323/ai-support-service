from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PositiveInt = Annotated[int, Field(gt=0)]
PositiveFloat = Annotated[float, Field(gt=0)]
TopK = Annotated[int, Field(ge=1, le=40)]

class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

class DatabaseSettings(Settings):
    pool_min: PositiveInt
    pool_max: PositiveInt
    pool_timeout: PositiveFloat
    statement_timeout_ms: PositiveInt

    @model_validator(mode="after")
    def check_pool(self):
        if self.pool_min > self.pool_max:
            raise ValueError("pool_min cannot exceed pool_max")
        return self

class EmbeddingSettings(Settings):
    model: Text
    cache_path: Text

class RetrievalSettings(Settings):
    mode: Literal["keyword", "semantic", "hybrid"]
    top_k: TopK
    candidate_k: Annotated[int, Field(ge=1, le=100)]
    rrf_constant: PositiveInt
    semantic_weight: PositiveFloat

class LLMSettings(Settings):
    model: Text
    temperature: Annotated[float, Field(ge=0, le=2)]
    timeout: PositiveFloat
    max_output_tokens: PositiveInt
    max_retries: Annotated[int, Field(ge=0)]

class AgentSettings(Settings):
    max_iterations: PositiveInt
    execution_timeout: PositiveFloat
    max_total_tokens: PositiveInt
    max_repeated_calls: PositiveInt

class BenchmarkSettings(Settings):
    retrieval_top_k: TopK
    directory: Text

class ToolSettings(Settings):
    order_search_limit: PositiveInt
    max_order_search_limit: PositiveInt
    max_argument_length: PositiveInt
    execution_timeout: PositiveFloat

    @model_validator(mode="after")
    def check_limits(self):
        if self.order_search_limit > self.max_order_search_limit:
            raise ValueError("order_search_limit cannot exceed maximum")
        return self

class APISettings(Settings):
    max_concurrent_investigations: PositiveInt

class StreamingSettings(Settings):
    poll_interval_seconds: PositiveFloat
    heartbeat_interval_seconds: PositiveFloat
    idle_timeout_seconds: PositiveFloat
    event_batch_size: PositiveInt