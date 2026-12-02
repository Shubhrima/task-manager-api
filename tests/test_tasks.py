from tests.conftest import make_auth_headers


def test_create_and_list_tasks(client, auth_headers):
    r = client.post("/tasks", json={"title": "Write tests"}, headers=auth_headers)
    assert r.status_code == 201
    assert r.json()["done"] is False

    r = client.get("/tasks", headers=auth_headers)
    assert r.status_code == 200
    assert len(r.json()) == 1


def test_empty_title_rejected(client, auth_headers):
    r = client.post("/tasks", json={"title": ""}, headers=auth_headers)
    assert r.status_code == 422


def test_update_task(client, auth_headers):
    task_id = client.post("/tasks", json={"title": "A"}, headers=auth_headers).json()["id"]
    r = client.patch(f"/tasks/{task_id}", json={"done": True}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["done"] is True
    assert r.json()["title"] == "A"  # untouched field is preserved


def test_delete_task(client, auth_headers):
    task_id = client.post("/tasks", json={"title": "A"}, headers=auth_headers).json()["id"]
    assert client.delete(f"/tasks/{task_id}", headers=auth_headers).status_code == 204
    assert client.get(f"/tasks/{task_id}", headers=auth_headers).status_code == 404


def test_users_cannot_see_each_others_tasks(client, auth_headers):
    task_id = client.post("/tasks", json={"title": "private"}, headers=auth_headers).json()["id"]
    other = make_auth_headers(client, username="mallory")
    assert client.get(f"/tasks/{task_id}", headers=other).status_code == 404
    assert client.get("/tasks", headers=other).json() == []