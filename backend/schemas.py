from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator

CustomerId = Annotated[str, StringConstraints(strict=True, pattern=r"^C-[0-9]{3}$")]
Complaint = Annotated[str, StringConstraints(strict=True, strip_whitespace=True,
                                             min_length=1, max_length=4000)]
Reason = Annotated[str, StringConstraints(strict=True, strip_whitespace=True,
                                          min_length=1, max_length=1000)]
NonNegative = Annotated[int, Field(strict=True, ge=0)]
Positive = Annotated[int, Field(strict=True, gt=0)]
EventStatus = Literal["success", "error", "blocked"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionCreate(Contract):
    customer_id: CustomerId


class ComplaintRequest(Contract):
    complaint: Complaint


class DecisionRequest(Contract):
    decision: Literal["approved", "rejected"]
    reason: Reason | None = None


class ExecutionContext(Contract):
    session_id: UUID
    ticket_id: UUID
    customer_id: CustomerId


class ToolResult(Contract):
    status: EventStatus
    data: JsonValue = None


class ActionProposal(Contract):
    action_id: UUID
    action_type: Literal["refund", "return"]
    order_id: str
    policy_id: str
    payment_id: str | None = None
    amount_paise: Positive | None = None
    status: Literal["pending", "approved", "rejected"]

    @model_validator(mode="after")
    def validate_action(self):
        if self.action_type == "refund":
            if not self.payment_id or self.amount_paise is None:
                raise ValueError("Refund requires payment and amount")
        elif self.payment_id is not None or self.amount_paise is not None:
            raise ValueError("Return cannot contain payment or refund amount")
        return self


class SqlTrace(Contract):
    sql: str
    params: JsonValue = None
    duration_ms: NonNegative
    status: Literal["success", "error"]


class ExecutionEvent(ExecutionContext):
    event_id: Positive | None = None
    kind: Literal["llm", "tool", "agent"]
    name: str = Field(min_length=1, max_length=100)
    arguments: dict[str, JsonValue] = Field(default_factory=dict)
    result: JsonValue = None
    sql_trace: list[SqlTrace] = Field(default_factory=list)
    status: EventStatus
    duration_ms: NonNegative
    input_tokens: NonNegative | None = None
    output_tokens: NonNegative | None = None
    created_at: datetime | None = None