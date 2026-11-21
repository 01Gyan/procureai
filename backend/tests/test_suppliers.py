def test_create_supplier(client):
    resp = client.post(
        "/suppliers",
        json={"name": "Havells India Ltd", "contact": "sales@havells.example"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "Havells India Ltd"
    assert body["contact"] == "sales@havells.example"


def test_create_supplier_without_contact(client):
    resp = client.post("/suppliers", json={"name": "Polycab Cables"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["contact"] is None


def test_create_supplier_requires_name(client):
    assert client.post("/suppliers", json={}).status_code == 422
    assert client.post("/suppliers", json={"name": ""}).status_code == 422


def test_create_supplier_duplicate_name_returns_409(client):
    first = client.post("/suppliers", json={"name": "Finolex Industries"})
    assert first.status_code == 201
    dup = client.post("/suppliers", json={"name": "Finolex Industries"})
    assert dup.status_code == 409
