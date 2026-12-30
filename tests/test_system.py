import csv
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import pytest
from scripts.generate_data import AS_OF, generate, write_csv


def parse_timestamp(value):
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None and value == parsed.isoformat(), value
    return parsed


def test_generated_data(tmp_path):
    generate(tmp_path)
    source = Path(__file__).resolve().parents[1] / "data"
    tables = {}
    for name, count in [("customers", 200), ("products", 100), ("orders", 1000), ("payments", 1200)]:
        file = tmp_path / f"{name}.csv"
        assert file.read_bytes() == (source / file.name).read_bytes(), name
        with file.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        tables[name] = {row[name[:-1] + "_id"]: row for row in rows}
        assert len(rows) == len(tables[name]) == count, name
    customers, products, orders, payments = (tables[k] for k in ("customers", "products", "orders", "payments"))
    groups = defaultdict(list)
    for order in orders.values():
        assert order["customer_id"] in customers
        assert order["product_id"] in products
        assert int(order["amount_paise"]) == int(products[order["product_id"]]["price_paise"]) > 0
        ordered = parse_timestamp(order["ordered_at"])
        assert ordered < AS_OF and parse_timestamp(order["expected_delivery_at"]) > ordered
        assert bool(order["delivered_at"]) == (order["status"] == "delivered")
        if order["delivered_at"]:
            assert ordered < parse_timestamp(order["delivered_at"]) <= AS_OF
    for payment in payments.values():
        order = orders[payment["order_id"]]
        assert payment["amount_paise"] == order["amount_paise"]
        created = parse_timestamp(payment["created_at"])
        assert parse_timestamp(order["ordered_at"]) < created <= AS_OF
        assert bool(payment["refunded_at"]) == (payment["status"] == "refunded")
        if payment["refunded_at"]:
            assert created < parse_timestamp(payment["refunded_at"]) <= AS_OF
        groups[payment["order_id"]].append(payment)
    assert groups.keys() == orders.keys()
    patterns = {key: tuple(p["status"] for p in sorted(group, key=lambda p: p["created_at"]))
                for key, group in groups.items()}
    assert Counter(patterns.values()) == {("successful", "successful"): 50, ("failed", "successful"): 40,
                                          ("refunded",): 30, ("failed", "failed"): 110, ("successful",): 770}
    for key, pattern in patterns.items():
        assert (orders[key]["status"] == "payment_failed") == all(s == "failed" for s in pattern)
    assert orders["ORD-0230"]["status"] == "payment_failed"
    for key in ("ORD-0231", "ORD-0232", "ORD-0233", "ORD-0234", "ORD-0235"):
        assert patterns[key] == ("successful",), key
    for key in ("ORD-0231", "ORD-0232", "ORD-0233"):
        order = orders[key]
        assert order["status"] == "delivered", key
        days = int(products[order["product_id"]]["return_window_days"])
        age = (AS_OF - parse_timestamp(order["delivered_at"])).days
        assert {"ORD-0231": 0 <= age <= days and days > 0,
                "ORD-0232": age > days > 0, "ORD-0233": days == 0}[key], key
    for key, delayed in [("ORD-0234", True), ("ORD-0235", False)]:
        order = orders[key]
        assert order["status"] == "in_transit", key
        assert (parse_timestamp(order["expected_delivery_at"]) < AS_OF) == delayed, key


def test_generated_data_empty_csv(tmp_path):
    path = tmp_path / "empty.csv"
    with pytest.raises(ValueError, match="Cannot write empty dataset"):
        write_csv(path, [])
    assert not path.exists()