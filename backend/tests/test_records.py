"""Documents, licences, fuel bills and importing from a spreadsheet."""

import io
from datetime import date, datetime, timedelta

import pytest
from openpyxl import Workbook

from tests.conftest import CAR, Tracker, approve, new_driver
from tests.test_api import alerts, today


def expiry_alerts(client):
    return [(a["type"].split("_")[0], a["severity"], a["resolved_at"] is None) for a in reversed(alerts(client)) if a["type"].startswith(("document", "licence"))]


def test_document_alert_follows_its_date(client, tracker):
    body = {"vehicle_id": tracker.id, "type": "puc", "expires_on": str(today() + timedelta(days=60))}
    doc = client.post("/api/documents", json=body).json()
    assert expiry_alerts(client) == []
    path = f"/api/documents/{doc['id']}"
    client.put(path, json=body | {"expires_on": str(today() + timedelta(days=30))})
    assert expiry_alerts(client) == [("document", "warning", True)]
    client.put(path, json=body | {"expires_on": str(today() - timedelta(days=1))})
    assert expiry_alerts(client) == [("document", "warning", False), ("document", "critical", True)]
    client.put(path, json=body | {"expires_on": str(today() - timedelta(days=1)), "number": "X"})
    assert len(expiry_alerts(client)) == 2  # nothing about the date changed
    client.delete(path)
    assert not any(is_open for *_, is_open in expiry_alerts(client))


def test_licence_alerts(client):
    driver = client.post("/api/drivers", json={"name": "Asha", "license_expiry": str(today() + timedelta(days=5))}).json()
    (alert,) = alerts(client)
    assert alert["driver_name"] == "Asha" and alert["vehicle_id"] is None and "Driving licence expires" in alert["message"]
    client.put(f"/api/drivers/{driver['id']}", json={"name": "Asha", "license_expiry": str(today() + timedelta(days=900))})
    assert expiry_alerts(client) == [("licence", "warning", False)]
    client.put(f"/api/drivers/{driver['id']}", json={"name": "Asha", "license_expiry": str(today() - timedelta(days=5)), "active": False})
    assert expiry_alerts(client) == [("licence", "warning", False)]  # nobody minds the licence of someone who left


def test_fuel_economy_is_measured_between_full_tanks(client, tracker):
    ids = []
    for day, (km, litres, full) in enumerate(((1000, 40, True), (1300, 15, False), (1600, 25, True), (2000, 25, True))):
        ids.append(client.post("/api/fuel", json=bill(tracker, day, km, quantity=litres, amount=litres * 100, full_tank=full)).json()["id"])
    span = {"start": today() - timedelta(days=30), "end": today()}
    assert client.get("/api/reports", params=span).json()["fuel_cost"] == 0  # nothing counts before someone has seen the bill
    assert {b["km_per_unit"] for b in client.get("/api/fuel").json()} == {None}
    for i in ids:
        approve(client, "fuel", i)
    bills = {b["odometer_km"]: b["km_per_unit"] for b in client.get("/api/fuel").json()}
    assert bills == {1000: None, 1300: None, 1600: pytest.approx(600 / 40), 2000: pytest.approx(400 / 25)}
    report = client.get("/api/reports", params=span).json()
    assert report["fuel_cost"] == 10500 and report["vehicles"][0]["fuel_cost"] == 10500
    assert client.delete(f"/api/fuel/{ids[0]}").status_code == 204


def bill(tracker, day, km, **more):
    n = f"B{day}-{km}"
    return {"vehicle_id": tracker.id, "filled_on": str(today() - timedelta(days=20 - day)), "quantity": 30, "amount": 3000, "odometer_km": km, "station": "Town Fuels", "bill_no": n} | more


@pytest.mark.parametrize("change, problem", [
    ({"filled_on": str(today() + timedelta(days=1))}, "future"), ({"filled_on": "2019-01-01"}, "before the vehicle was built"), ({"amount": 300}, "cannot be right"), ({"amount": 30000}, "cannot be right"),
    ({"quantity": 50, "amount": 5000}, "does not fit"), ({"bill_no": "b5 1500"}, "already entered"), ({"odometer_km": 1400}, "already at 1500"), ({"odometer_km": 40000}, "Check the odometer"),
    ({"filled_on": str(today() - timedelta(days=15)), "quantity": 30, "amount": 3000, "odometer_km": 1500, "station": "Other"}, "same date, quantity and amount"), ({"bill_no": ""}, None), ({"station": None}, None),
])
def test_impossible_bills_are_refused(client, change, problem):
    t = Tracker(client, tank_capacity=40)
    assert client.post("/api/fuel", json=bill(t, 5, 1500)).status_code == 201
    good = bill(t, 9, 1900)
    r = client.post("/api/fuel", json=good | change)
    assert r.status_code == 422 and (problem is None or problem in r.json()["detail"])
    assert client.post("/api/fuel", json=good).status_code == 201
    assert "only at" in client.post("/api/fuel", json=bill(t, 1, 1700)).json()["detail"]


# ---------- Import ----------


def send(client, kind, content, save=True):
    return client.post(f"/api/import/{kind}", params={"save": save}, content=content if isinstance(content, bytes) else content.encode())


@pytest.mark.parametrize("kind", ["vehicles", "drivers", "fuel"])
def test_the_template_itself_imports(client, kind):
    if kind == "fuel":
        Tracker(client, plate="KA01AB1234", year=2023)
    file = client.get(f"/api/import/{kind}/template.csv").content
    assert send(client, kind, file, save=False).json() == {"rows": 1, "saved": 0, "problems": []}
    assert send(client, kind, file).json()["saved"] == 1


def test_one_bad_row_stops_the_whole_import(client):
    client.post("/api/vehicles", json=CAR | {"plate": "KA 01 U 0001"})
    file = "name,plate,make,model,year,fuel_type,insurance_expiry\nA,KA01P0001,Tata,Ace,2022,diesel,31/12/2027\nB,ka-01-u-1,Tata,Ace,2022,diesel,\nC,KA01P0003,Tata,Ace,2022,coal,\nD,ka 01 p 0001,Tata,Ace,2022,cng,\nE,KA01P0005,Tata,Ace,2022,cng,31-31-2027\n"
    out = send(client, "vehicles", file).json()
    assert out["saved"] == 0 and [p["row"] for p in out["problems"]] == [3, 4, 5, 6]
    assert "already in use" in out["problems"][0]["problem"]
    assert len(client.get("/api/vehicles").json()) == 1


def test_excel_file_with_links_to_other_records(client):
    branch = client.post("/api/branches", json={"name": "Depot"}).json()["id"]
    driver = new_driver(client, "Asha Rao")
    book = Workbook()
    book.active.append(["Name", "Plate", "Make", "Model", "Year", "Fuel type", "Tracker IMEI", "Driver", "Branch", "Insurance expiry", "Odometer km"])
    book.active.append(["Van", "ka01b1", "Tata", "Ace", 2022, "Diesel", 860000000000001, "asha rao", "depot", datetime(2027, 3, 31), 1234.5])
    file = io.BytesIO()
    book.save(file)
    assert send(client, "vehicles", file.getvalue()).json() == {"rows": 1, "saved": 1, "problems": []}
    v = client.get("/api/vehicles").json()[0]
    assert (v["tracker_uid"], v["driver_id"], v["branch_id"], v["insurance_expiry"], v["state"]["odometer_km"], v["last_service_km"]) == ("860000000000001", driver, branch, str(date(2027, 3, 31)), 1234.5, 1234.5)


def test_unreadable_files_are_refused(client):
    for content in (b"", b"PK\x03\x04 not a real workbook", b"name\n", b"colour,name\nred,x\n", b"\x00\xff\x81\x8d"):
        assert send(client, "drivers", content).status_code == 422, content
    assert send(client, "drivers", b"name\n" + b"x" * 2_100_000).status_code == 413
    assert client.get("/api/drivers").json() == []
