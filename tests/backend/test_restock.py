"""
Tests for restock order API endpoints.
"""
from datetime import date, timedelta

import pytest


class TestRestockForecastData:
    """Forecasts must carry the purchasing data restocking relies on."""

    def test_forecasts_include_purchasing_fields(self, client):
        data = client.get("/api/demand").json()
        assert len(data) > 0
        for forecast in data:
            assert forecast["unit_cost"] > 0
            assert forecast["supplier"]
            assert forecast["lead_time_days"] > 0


class TestRestockOrderEndpoints:
    """Test suite for restock order endpoints."""

    def test_list_empty_initially(self, client):
        response = client.get("/api/restock-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restock_order(self, client):
        # GSK-203: unit cost 6.40, lead time 7 days
        payload = {"budget": 1000, "items": [{"item_sku": "GSK-203", "quantity": 100}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["status"] == "Submitted"
        assert order["total_cost"] == 640.0
        assert order["budget"] == 1000
        assert order["lead_time_days"] == 7
        assert order["submitted_date"] == date.today().isoformat()
        assert order["expected_delivery"] == (date.today() + timedelta(days=7)).isoformat()
        assert order["items"][0]["item_sku"] == "GSK-203"
        assert order["items"][0]["line_total"] == 640.0

    def test_order_lead_time_is_longest_item(self, client):
        # FLT-405 lead time 5 days, MTR-304 lead time 21 days
        payload = {
            "budget": 10000,
            "items": [
                {"item_sku": "FLT-405", "quantity": 10},
                {"item_sku": "MTR-304", "quantity": 5},
            ],
        }
        order = client.post("/api/restock-orders", json=payload).json()
        assert order["lead_time_days"] == 21
        assert order["total_cost"] == pytest.approx(10 * 9.8 + 5 * 215.0)

    def test_created_order_appears_in_list_newest_first(self, client):
        for sku in ("GSK-203", "FLT-405"):
            payload = {"budget": 1000, "items": [{"item_sku": sku, "quantity": 1}]}
            assert client.post("/api/restock-orders", json=payload).status_code == 201

        orders = client.get("/api/restock-orders").json()
        assert len(orders) == 2
        assert orders[0]["items"][0]["item_sku"] == "FLT-405"
        assert orders[0]["id"] != orders[1]["id"]

    def test_client_cannot_set_prices(self, client):
        """Extra unit_cost sent by the client must be ignored in favour of server data."""
        payload = {
            "budget": 1000,
            "items": [{"item_sku": "GSK-203", "quantity": 100, "unit_cost": 0.01}],
        }
        order = client.post("/api/restock-orders", json=payload).json()
        assert order["items"][0]["unit_cost"] == 6.4

    def test_over_budget_rejected(self, client):
        payload = {"budget": 100, "items": [{"item_sku": "GSK-203", "quantity": 100}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "budget" in response.json()["detail"].lower()
        assert client.get("/api/restock-orders").json() == []

    def test_exact_budget_accepted(self, client):
        payload = {"budget": 640, "items": [{"item_sku": "GSK-203", "quantity": 100}]}
        assert client.post("/api/restock-orders", json=payload).status_code == 201

    def test_unknown_sku_rejected(self, client):
        payload = {"budget": 1000, "items": [{"item_sku": "NOPE-000", "quantity": 1}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "NOPE-000" in response.json()["detail"]

    def test_empty_items_rejected(self, client):
        response = client.post("/api/restock-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 400

    def test_duplicate_sku_rejected(self, client):
        payload = {
            "budget": 1000,
            "items": [
                {"item_sku": "GSK-203", "quantity": 1},
                {"item_sku": "GSK-203", "quantity": 2},
            ],
        }
        assert client.post("/api/restock-orders", json=payload).status_code == 400

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_non_positive_quantity_rejected(self, client, quantity):
        payload = {"budget": 1000, "items": [{"item_sku": "GSK-203", "quantity": quantity}]}
        assert client.post("/api/restock-orders", json=payload).status_code == 422

    def test_negative_budget_rejected(self, client):
        payload = {"budget": -1, "items": [{"item_sku": "GSK-203", "quantity": 1}]}
        assert client.post("/api/restock-orders", json=payload).status_code == 422

    def test_restock_orders_do_not_affect_orders_or_dashboard(self, client):
        before_orders = len(client.get("/api/orders").json())
        before_summary = client.get("/api/dashboard/summary").json()

        payload = {"budget": 1000, "items": [{"item_sku": "GSK-203", "quantity": 10}]}
        client.post("/api/restock-orders", json=payload)

        assert len(client.get("/api/orders").json()) == before_orders
        assert client.get("/api/dashboard/summary").json() == before_summary
