"""
Tests for task API endpoints.
"""
import pytest


NEW_TASK = {"title": "Review reorder points", "priority": "high", "dueDate": "2025-10-20"}


class TestTaskEndpoints:
    """Test suite for task endpoints."""

    def test_list_empty_initially(self, client):
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        response = client.post("/api/tasks", json=NEW_TASK)
        assert response.status_code == 201

        task = response.json()
        assert task["title"] == "Review reorder points"
        assert task["priority"] == "high"
        assert task["dueDate"] == "2025-10-20"
        assert task["status"] == "pending"

    def test_created_task_id_avoids_client_mock_ids(self, client):
        """Client mock tasks use ids 1-4; API ids must not collide with them."""
        task = client.post("/api/tasks", json=NEW_TASK).json()
        assert task["id"] >= 1000

    def test_create_task_trims_title(self, client):
        task = client.post("/api/tasks", json={**NEW_TASK, "title": "  Trim me  "}).json()
        assert task["title"] == "Trim me"

    def test_priority_defaults_to_medium(self, client):
        response = client.post("/api/tasks", json={"title": "No priority", "dueDate": "2025-10-20"})
        assert response.status_code == 201
        assert response.json()["priority"] == "medium"

    def test_list_returns_newest_first(self, client):
        client.post("/api/tasks", json={**NEW_TASK, "title": "first"})
        client.post("/api/tasks", json={**NEW_TASK, "title": "second"})

        titles = [t["title"] for t in client.get("/api/tasks").json()]
        assert titles == ["second", "first"]

    @pytest.mark.parametrize("payload", [
        {"title": "", "priority": "high", "dueDate": "2025-10-20"},
        {"title": "   ", "priority": "high", "dueDate": "2025-10-20"},
        {"title": "x", "priority": "urgent", "dueDate": "2025-10-20"},
        {"title": "x", "priority": "high", "dueDate": "not-a-date"},
        {"title": "x", "priority": "high"},
        {"priority": "high", "dueDate": "2025-10-20"},
    ])
    def test_create_task_validation(self, client, payload):
        response = client.post("/api/tasks", json=payload)
        assert response.status_code == 422
        assert client.get("/api/tasks").json() == []

    def test_toggle_task(self, client):
        task_id = client.post("/api/tasks", json=NEW_TASK).json()["id"]

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        # Toggling again returns to pending
        assert client.patch(f"/api/tasks/{task_id}").json()["status"] == "pending"

    def test_toggle_nonexistent_task(self, client):
        response = client.patch("/api/tasks/999999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_delete_task(self, client):
        task_id = client.post("/api/tasks", json=NEW_TASK).json()["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 204
        assert client.get("/api/tasks").json() == []

    def test_delete_nonexistent_task(self, client):
        response = client.delete("/api/tasks/999999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_ids_stay_unique_after_delete(self, client):
        first = client.post("/api/tasks", json=NEW_TASK).json()["id"]
        second = client.post("/api/tasks", json=NEW_TASK).json()["id"]
        client.delete(f"/api/tasks/{first}")

        third = client.post("/api/tasks", json=NEW_TASK).json()["id"]
        assert third not in (first, second)
