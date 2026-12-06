def test_create_supplier(v2_buyer_client):
    resp = v2_buyer_client.post(
        "/suppliers",
        json={"name": "Havells India Ltd", "contact": "sales@havells.example"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "Havells India Ltd"
    assert body["contact"] == "sales@havells.example"


def test_create_supplier_without_contact(v2_buyer_client):
    resp = v2_buyer_client.post("/suppliers", json={"name": "Polycab Cables"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["contact"] is None


def test_create_supplier_requires_name(v2_buyer_client):
    assert v2_buyer_client.post("/suppliers", json={}).status_code == 422
    assert v2_buyer_client.post("/suppliers", json={"name": ""}).status_code == 422


def test_create_supplier_duplicate_name_returns_409(v2_buyer_client):
    first = v2_buyer_client.post("/suppliers", json={"name": "Finolex Industries"})
    assert first.status_code == 201
    dup = v2_buyer_client.post("/suppliers", json={"name": "Finolex Industries"})
    assert dup.status_code == 409


# ---- GET /suppliers ---------------------------------------------------------


def test_list_suppliers_returns_persisted_rows_alphabetical(client, v2_buyer_client):
    # Use test-prefixed names so they cannot collide with operator-seeded
    # rows (Meridian / Northstar / Volteq) that may already live in the DB.
    pre = {row["name"] for row in v2_buyer_client.get("/suppliers").json()}
    fixture_names = (
        "ZZTest Gamma Supplies",
        "ZZTest Alpha Trading",
        "ZZTest Beta Industries",
    )
    for name in fixture_names:
        assert v2_buyer_client.post("/suppliers", json={"name": name}).status_code == 201

    resp = v2_buyer_client.get("/suppliers")
    assert resp.status_code == 200
    body = resp.json()
    # Every row carries the SupplierRead shape.
    for row in body:
        assert {"id", "name", "contact", "created_at", "updated_at"} <= set(row.keys())
    delta_names = {row["name"] for row in body} - pre
    assert delta_names == set(fixture_names)
    # Alphabetical ordering is stable regardless of what pre-existed.
    returned_names = [row["name"] for row in body]
    assert returned_names == sorted(returned_names, key=str.lower)


def test_list_suppliers_empty_delta_when_nothing_added_this_test(client, v2_buyer_client):
    """Isolated via SAVEPOINT fixture — the test itself writes nothing."""
    pre = {row["name"] for row in v2_buyer_client.get("/suppliers").json()}
    post = {row["name"] for row in v2_buyer_client.get("/suppliers").json()}
    assert post == pre


def test_list_suppliers_includes_newly_created_and_reports_409_on_duplicate(client, v2_buyer_client):
    pre = {row["name"] for row in v2_buyer_client.get("/suppliers").json()}
    first = v2_buyer_client.post("/suppliers", json={"name": "Havells India Ltd"})
    assert first.status_code == 201

    after_create = {row["name"] for row in v2_buyer_client.get("/suppliers").json()}
    assert "Havells India Ltd" in after_create - pre

    dup = v2_buyer_client.post("/suppliers", json={"name": "Havells India Ltd"})
    assert dup.status_code == 409
    # Duplicate failure must not alter the list.
    after_dup = {row["name"] for row in v2_buyer_client.get("/suppliers").json()}
    assert after_dup == after_create
