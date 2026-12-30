from uuid import uuid4
import pytest
from pydantic import ValidationError
from backend.config import AppConfig, load_config
from backend.schemas import (
    SessionCreate, ComplaintRequest, DecisionRequest,
    ExecutionContext, ActionProposal, SqlTrace,
)

@pytest.mark.parametrize("model,payload", [
    (SessionCreate, {"customer_id": ""}),
    (SessionCreate, {"customer_id": "C-001", "admin": True}),
    (ComplaintRequest, {"complaint": "   "}),
    (ComplaintRequest, {"complaint": 123}),
    (ComplaintRequest, {"complaint": "x" * 4001}),
    (DecisionRequest, {"decision": "approve"}),
    (DecisionRequest, {"decision": "approved", "reason": ""}),
    (ExecutionContext, {"session_id": "invalid", "ticket_id": str(uuid4()),
                        "customer_id": "C-001"}),
])
def test_invalid_requests(model, payload):
    with pytest.raises(ValidationError):
        model.model_validate(payload)

def test_valid_requests():
    assert SessionCreate(customer_id="C-001").customer_id == "C-001"
    assert ComplaintRequest(complaint="  Charged twice  ").complaint == "Charged twice"
    assert DecisionRequest(decision="rejected").reason is None
    context = ExecutionContext(session_id=uuid4(), ticket_id=uuid4(), customer_id="C-001")
    assert ExecutionContext.model_validate_json(context.model_dump_json()) == context

def test_action_contract():
    base = dict(action_id=uuid4(), order_id="ORD-0001",
                policy_id="POL-001", status="pending")
    refund = base | dict(action_type="refund", payment_id="PAY-0002", amount_paise=249900)
    assert ActionProposal(**refund).amount_paise == 249900
    assert ActionProposal(**base, action_type="return").payment_id is None
    for changes in [{"amount_paise": -1}, {"amount_paise": 2.5},
                    {"payment_id": None}, {"action_type": "return"}]:
        with pytest.raises(ValidationError):
            ActionProposal(**(refund | changes))
    with pytest.raises(ValidationError):
        SqlTrace(sql="SELECT 1", duration_ms=-1, status="success")

@pytest.mark.parametrize("section,changes", [
    ("database", {"pool_min": 5, "pool_max": 2}),
    ("database", {"pool_timeout": 0}),
    ("retrieval", {"mode": "unknown"}),
    ("retrieval", {"semantic_weight": -1}),
    ("retrieval", {"semantic_weight": float("inf")}),
    ("retrieval", {"top_k": 41}),
    ("retrieval", {"unknown_parameter": 1}),
    ("llm", {"timeout": "30"}),
    ("llm", {"max_retries": -1}),
    ("agent", {"max_iterations": 0}),
    ("benchmarks", {"retrieval_top_k": 0}),
])
def test_invalid_configuration(section, changes):
    raw = load_config().model_dump()
    raw[section].update(changes)
    with pytest.raises(ValidationError):
        AppConfig.model_validate(raw)

def test_missing_configuration():
    raw = load_config().model_dump()
    del raw["retrieval"]["semantic_weight"]
    with pytest.raises(ValidationError):
        AppConfig.model_validate(raw)