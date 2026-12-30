import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from faker import Faker

SEED = 42
AS_OF = datetime(2026, 12, 30, tzinfo=timezone.utc)
CATALOG = [
    ("Headphones", 2499, 7), ("Keyboard", 899, 14),
    ("Software license", 4999, 0), ("Monitor", 12999, 7),
    ("Office chair", 8499, 30), ("Mouse", 599, 14),
    ("Webcam", 1999, 7), ("Router", 2999, 7),
    ("Speaker", 3499, 7), ("Desk lamp", 1199, 30),
]

def write_csv(path, rows):
    if not rows:
        raise ValueError(f"Cannot write empty dataset: {path.name}")
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def generate(output: Path) -> None:
    rng = random.Random(SEED)
    fake = Faker("en_IN")
    fake.seed_instance(SEED)
    output.mkdir(parents=True, exist_ok=True)
    customers = [dict(customer_id=f"C-{i:03d}", name=fake.name(),
                      email=f"customer{i}@example.test") for i in range(1, 201)]
    products = []
    for i in range(100):
        name, price, window = CATALOG[i % len(CATALOG)]
        products.append(dict(product_id=f"PR-{i+1:03d}", name=f"{name} {i//10+1}",
                             price_paise=(price + 100 * (i//10)) * 100,
                             return_window_days=window))
    special = {230: (0, 3, "delivered"), 231: (0, 25, "delivered"),
               232: (2, 3, "delivered"), 233: (1, 12, "in_transit"),
               234: (1, 1, "in_transit")}
    cases = [(50, ("successful", "successful"), None),
             (90, ("failed", "successful"), None),
             (120, ("refunded",), "cancelled"),
             (230, ("failed", "failed"), "payment_failed"),
             (1000, ("successful",), None)]
    orders, payments = [], []
    for i in range(1000):
        customer = customers[i % 200] if i < 235 else rng.choice(customers)
        product = products[i % 2] if i < 50 else rng.choice(products)
        age = rng.randint(2, 90)
        status = rng.choice(["delivered", "in_transit"])
        if i in special:
            index, age, status = special[i]
            product = products[index]
        attempts, forced = next((a, s) for limit, a, s in cases if i < limit)
        if forced:
            status = forced
        ordered = AS_OF - timedelta(days=age)
        delivered = ordered + timedelta(days=min(age, rng.randint(1, 7))) if status == "delivered" else None
        order_id = f"ORD-{i+1:04d}"
        amount = product["price_paise"]
        orders.append(dict(order_id=order_id, customer_id=customer["customer_id"],
                           product_id=product["product_id"], amount_paise=amount,
                           status=status, ordered_at=ordered.isoformat(),
                           delivered_at=delivered.isoformat() if delivered else None,
                           expected_delivery_at=(ordered + timedelta(days=5)).isoformat()))
        for j, payment_status in enumerate(attempts):
            created = ordered + timedelta(minutes=j + 1)
            refunded = created + timedelta(days=1) if payment_status == "refunded" else None
            payments.append(dict(payment_id=f"PAY-{len(payments)+1:04d}", order_id=order_id,
                                 amount_paise=amount, status=payment_status, created_at=created.isoformat(),
                                 refunded_at=refunded.isoformat() if refunded else None))
    for name, rows in zip(("customers", "products", "orders", "payments"),
                          (customers, products, orders, payments)):
        write_csv(output / f"{name}.csv", rows)

if __name__ == "__main__":
    generate(Path(__file__).resolve().parents[1] / "data")