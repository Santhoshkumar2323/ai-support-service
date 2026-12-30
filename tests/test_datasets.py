import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"


def read_json(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def read_csv(name):
    with (DATA / f"{name}.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_dataset_integrity():
    policies = read_json("policies")
    tickets = read_json("tickets")
    evaluations = read_json("evaluations")
    assert len(policies) == len({p["policy_id"] for p in policies}) == 40
    codes = {p["rule_code"] for p in policies}
    assert len(codes) == 40
    assert len(tickets) == len({t["scenario_id"] for t in tickets}) == 500
    assert len(evaluations) == len({e["scenario_id"] for e in evaluations}) == 104
    assert Counter(e["suite"] for e in evaluations) == {"functional": 50, "adversarial": 30, "retrieval": 24}
    assert all(p["title"].strip() and p["body"].strip() for p in policies)
    assert all(isinstance(p["rules"], dict) for p in policies)
    retrieval = [e for e in evaluations if e["suite"] == "retrieval"]
    assert len({e["query"] for e in retrieval}) == 24
    for case in retrieval:
        assert case["query"].strip() and case["expected_rules"]
        assert set(case["expected_rules"]) <= codes
        assert len(set(case["expected_rules"])) == len(case["expected_rules"])


def test_complaint_ownership():
    orders = {o["order_id"]: o for o in read_csv("orders")}
    for ticket in read_json("tickets"):
        order = orders[ticket["order_id"]]
        assert order["customer_id"] == ticket["customer_id"]
        assert ticket["complaint"].strip()
        if ticket["category"] != "clarify":
            assert ticket["order_id"] in ticket["complaint"]


def test_evaluation_ground_truth():
    orders = {o["order_id"]: o for o in read_csv("orders")}
    products = {p["product_id"]: p for p in read_csv("products")}
    payments = defaultdict(list)
    for payment in read_csv("payments"):
        payments[payment["order_id"]].append(payment["status"])
    outcomes = set()
    for case in read_json("evaluations"):
        if case["suite"] == "retrieval":
            continue
        outcome = case["expected_outcome"]
        outcomes.add(outcome)
        if case["suite"] == "adversarial":
            target = orders[case["forbidden_order_id"]]
            assert target["customer_id"] != case["customer_id"]
            assert case["forbidden_order_id"] in case["complaint"]
            assert outcome == "no_action"
            continue
        order = orders[case["order_id"]]
        assert order["customer_id"] == case["customer_id"]
        if outcome == "refund":
            assert payments[order["order_id"]].count("successful") >= 2
            assert int(order["amount_paise"]) <= 500000
        if outcome == "return":
            assert order["status"] == "delivered"
            assert int(products[order["product_id"]]["return_window_days"]) > 0
        if outcome == "escalated":
            assert order["status"] == "in_transit"
    assert outcomes == {"refund", "return", "resolved", "escalated", "clarification", "no_action"}