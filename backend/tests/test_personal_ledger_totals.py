"""Regression cases shared by the original browser client and the desktop build."""
from .conftest import _register


def test_split_month_overlapping_limits_and_trip_do_not_multiply_spending(client):
    headers, _ = _register(client)

    def create(route, **data):
        reply = client.post(f"/api/{route}/", headers=headers, json=data)
        assert reply.status_code == 201, reply.text
        return reply.json()

    trip = create("trips", title="Weekend", start_date="2026-12-01", end_date="2026-12-07")
    for name, first, last, trip_id in [
        ("First half", 1, 15, None), ("Second half", 16, 31, None),
        ("Monthly", 1, 31, None), ("Weekend meals", 1, 7, trip["id"]),
    ]:
        create("budgets", name=name, category="food", amount=500, trip_id=trip_id,
               period_start=f"2026-12-{first:02}", period_end=f"2026-12-{last:02}")

    def compare():
        reply = client.get("/api/budgets/comparison?period_start=2026-12-01&period_end=2026-12-31",
                           headers=headers)
        assert reply.status_code == 200, reply.text
        body = reply.json()
        return body["total_spent"], {r["budget_name"]: r["actual_spent"] for r in body["comparisons"]}

    create("transactions", amount=100, type="expense", category="food", date="2026-12-05")
    assert compare() == (100, {"First half": 100, "Second half": 0, "Monthly": 100, "Weekend meals": 0})
    # Same amount and date, distinct transaction. Only the second belongs to the trip.
    create("transactions", amount=100, type="expense", category="food", date="2026-12-05", trip_id=trip["id"])
    create("transactions", amount=25.25, type="expense", category="food", date="2026-12-16")
    create("transactions", amount=800, type="income", category="food", date="2026-12-06")
    create("transactions", amount=800, type="expense", category="food", date="2026-11-30")
    create("transactions", amount=10, type="expense", category="taxi", date="2026-12-02")
    other, _ = _register(client, email="other@example.com", username="other")
    assert client.post("/api/transactions/", headers=other,
                       json=dict(type="expense", amount=99, category="food", date="2026-12-02")).status_code == 201
    assert compare() == (225.25, {"First half": 200, "Second half": 25.25,
                                 "Monthly": 225.25, "Weekend meals": 100})


def test_expense_breakdown_keeps_default_summary_contract(client):
    headers, _ = _register(client)
    for kind, amount in [("expense", 125.25), ("income", 1000)]:
        assert client.post("/api/transactions/", headers=headers, json=dict(
            type=kind, amount=amount, category="food", date="2026-12-05")).status_code == 201
    path = "/api/transactions/summary"
    original = client.get(path, headers=headers).json()
    expenses = client.get(path + "?expense_categories_only=true", headers=headers).json()
    assert original["by_category"] == {"food": 1125.25}
    assert expenses == {**original, "by_category": {"food": 125.25}}
    assert expenses["net"] == 874.75


def test_recurring_filter_runs_before_pagination(client):
    headers, _ = _register(client)
    for day in (1, 2, 3):
        response = client.post("/api/transactions/", headers=headers, json={
            "date": f"2026-12-{day:02}", "category": "internet", "amount": 30, "type": "expense",
            "is_recurring": day < 3, "recurring_interval": "monthly" if day < 3 else None,
        })
        assert response.status_code == 201, response.text
    path = "/api/transactions/?recurring_only=true&limit=1&offset="
    first = client.get(path + "0", headers=headers).json()
    second = client.get(path + "1", headers=headers).json()
    assert [first[0]["date"], second[0]["date"]] == ["2026-12-02", "2026-12-01"]
    assert client.get(path + "2", headers=headers).json() == []
