def test_register_and_login(client):
    r = client.post("/auth/register", json={"username": "bob", "password": "password123"})
    assert r.status_code == 201
    assert "password" not in r.json() and "hashed_password" not in r.json()

    r = client.post("/auth/login", data={"username": "bob", "password": "password123"})
    assert r.status_code == 200
    assert r.json()["token_type"] == "bearer"


def test_duplicate_username_rejected(client):
    body = {"username": "bob", "password": "password123"}
    client.post("/auth/register", json=body)
    assert client.post("/auth/register", json=body).status_code == 409


def test_wrong_password_rejected(client):
    client.post("/auth/register", json={"username": "bob", "password": "password123"})
    r = client.post("/auth/login", data={"username": "bob", "password": "wrongpass1"})
    assert r.status_code == 401


def test_short_password_rejected(client):
    r = client.post("/auth/register", json={"username": "bob", "password": "short"})
    assert r.status_code == 422


def test_tasks_require_auth(client):
    assert client.get("/tasks").status_code == 401