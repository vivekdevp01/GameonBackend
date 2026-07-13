"""Full backend regression + feature tests for Game On India CMS update.

Covers:
- Public GET endpoints (branches, card-offers, contact-info, games, offers, upcoming, testimonials)
- New contact detail values (phones/emails/addresses per branch)
- Admin auth (login, wrong password, /admin/me, missing token)
- Admin CRUD on card_offers (create + list + delete round trip)
- Admin branch update (PUT) and persistence via public GET
- Admin contact-info update and persistence
- Admin submissions viewer
- Public form submissions (bookings, franchise, careers, contact) still work
"""
import os
import uuid
from pathlib import Path

import pytest
import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / "frontend" / ".env")

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE:
    pytest.skip("REACT_APP_BACKEND_URL not set", allow_module_level=True)

ADMIN_USER = "Gameonindia"
ADMIN_PASS = "Alok@1984"


@pytest.fixture(scope="session")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def admin_token(client):
    r = client.post(f"{BASE}/api/admin/login",
                    json={"username": ADMIN_USER, "password": ADMIN_PASS},
                    timeout=15)
    assert r.status_code == 200, f"admin_login failed: {r.status_code} {r.text}"
    data = r.json()
    assert "token" in data and isinstance(data["token"], str) and len(data["token"]) > 10
    return data["token"]


@pytest.fixture(scope="session")
def auth_client(admin_token):
    s = requests.Session()
    s.headers.update({
        "Content-Type": "application/json",
        "Authorization": f"Bearer {admin_token}",
    })
    return s


# ---------- Public branch data ----------
class TestBranchesContactDetails:
    """Verify the NEW contact details per feature list."""

    EXPECTED = {
        "jalandhar": {
            "phone": "+91 77106 61100",
            "email": "gameonjalandhar@gmail.com",
        },
        "amritsar": {
            "phone": "+91 75086 61100",
            "email": "gameonamritsar@gmail.com",
        },
        "zirakpur": {
            "phone": "+91 91676 61100",
            "email": "gameonzirakpur@gmail.com",
            "address": "Lower Ground Floor, Orbit Signature Walk, VIP Rd, Zirakpur, Punjab 140603",
        },
        "pune": {
            "phone": "+91 84376 61100",
            "email": "gameonpune@gmail.com",
        },
    }

    def test_branches_list_all_four(self, client):
        r = client.get(f"{BASE}/api/branches", timeout=15)
        assert r.status_code == 200
        branches = r.json()
        assert isinstance(branches, list)
        assert len(branches) == 4
        slugs = sorted(b["slug"] for b in branches)
        assert slugs == ["amritsar", "jalandhar", "pune", "zirakpur"]

    @pytest.mark.parametrize("slug", ["jalandhar", "amritsar", "zirakpur", "pune"])
    def test_branch_contact_details(self, client, slug):
        r = client.get(f"{BASE}/api/branches/{slug}", timeout=15)
        assert r.status_code == 200
        b = r.json()
        exp = self.EXPECTED[slug]
        assert b["phone"] == exp["phone"], f"{slug} phone mismatch: {b['phone']}"
        assert b["email"] == exp["email"], f"{slug} email mismatch: {b['email']}"
        if "address" in exp:
            assert b["address"] == exp["address"], f"{slug} address mismatch"
        # No mongo _id leaking
        assert "_id" not in b


class TestBranchCardOffers:
    def test_jalandhar_has_four_card_offers(self, client):
        r = client.get(f"{BASE}/api/branches/jalandhar", timeout=15)
        assert r.status_code == 200
        b = r.json()
        assert "card_offers" in b and isinstance(b["card_offers"], list)
        assert len(b["card_offers"]) == 4
        # Sort by order then verify values (500->500, 1000->1000, 2000->2500, 5000->7000)
        sorted_co = sorted(b["card_offers"], key=lambda c: c.get("order", 0))
        expected_pairs = [(500, 500), (1000, 1000), (2000, 2500), (5000, 7000)]
        actual = [(c["card_value"], c["points"]) for c in sorted_co]
        assert actual == expected_pairs

    @pytest.mark.parametrize("slug", ["jalandhar", "amritsar", "zirakpur", "pune"])
    def test_card_offers_filter_by_branch(self, client, slug):
        r = client.get(f"{BASE}/api/card-offers?branch={slug}", timeout=15)
        assert r.status_code == 200
        arr = r.json()
        assert isinstance(arr, list)
        assert len(arr) == 4
        for c in arr:
            assert c["branch_slug"] == slug


class TestContactInfo:
    def test_contact_info_fields(self, client):
        r = client.get(f"{BASE}/api/contact-info", timeout=15)
        assert r.status_code == 200
        d = r.json()
        for key in ("whatsapp_number", "seo_title", "seo_description", "seo_keywords"):
            assert key in d and d[key], f"missing/empty {key}"
        assert d["whatsapp_number"] == "917710661100"


# ---------- Admin auth ----------
class TestAdminAuth:
    def test_login_success(self, client):
        r = client.post(f"{BASE}/api/admin/login",
                        json={"username": ADMIN_USER, "password": ADMIN_PASS},
                        timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert isinstance(d.get("token"), str) and len(d["token"]) > 10

    def test_login_wrong_password(self, client):
        r = client.post(f"{BASE}/api/admin/login",
                        json={"username": ADMIN_USER, "password": "wrong"},
                        timeout=15)
        assert r.status_code == 401

    def test_admin_list_without_token_returns_401(self, client):
        r = client.get(f"{BASE}/api/admin/branches", timeout=15)
        assert r.status_code == 401

    def test_admin_list_with_token_returns_branches(self, auth_client):
        r = auth_client.get(f"{BASE}/api/admin/branches", timeout=15)
        assert r.status_code == 200
        arr = r.json()
        assert isinstance(arr, list) and len(arr) == 4

    def test_admin_me(self, auth_client):
        r = auth_client.get(f"{BASE}/api/admin/me", timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert d["username"] == ADMIN_USER
        assert d["role"] == "admin"


# ---------- Admin CRUD ----------
class TestAdminBranchUpdate:
    def test_update_branch_and_verify_persistence(self, client, auth_client):
        # Get a branch id
        r = auth_client.get(f"{BASE}/api/admin/branches", timeout=15)
        assert r.status_code == 200
        branches = r.json()
        target = next(b for b in branches if b["slug"] == "pune")
        original_parking = target["parking"]
        new_parking = f"TEST_PARKING_{uuid.uuid4().hex[:6]}"

        # Update
        target["parking"] = new_parking
        upd = auth_client.put(f"{BASE}/api/admin/branches/{target['id']}",
                              json=target, timeout=15)
        assert upd.status_code == 200, upd.text
        assert upd.json()["parking"] == new_parking

        # Verify via public GET
        pub = client.get(f"{BASE}/api/branches/pune", timeout=15)
        assert pub.status_code == 200
        assert pub.json()["parking"] == new_parking

        # Restore
        target["parking"] = original_parking
        auth_client.put(f"{BASE}/api/admin/branches/{target['id']}",
                        json=target, timeout=15)


class TestAdminCardOfferCRUD:
    def test_create_list_delete(self, client, auth_client):
        # CREATE
        payload = {
            "branch_slug": "amritsar",
            "card_value": 9999,
            "points": 12345,
            "bonus_note": "TEST_offer",
            "order": 99,
        }
        cr = auth_client.post(f"{BASE}/api/admin/card_offers", json=payload, timeout=15)
        assert cr.status_code == 201, cr.text
        created = cr.json()
        assert created["card_value"] == 9999
        assert "id" in created
        new_id = created["id"]

        # LIST via public
        lst = client.get(f"{BASE}/api/card-offers?branch=amritsar", timeout=15)
        assert lst.status_code == 200
        ids = [c["id"] for c in lst.json()]
        assert new_id in ids

        # DELETE
        dr = auth_client.delete(f"{BASE}/api/admin/card_offers/{new_id}", timeout=15)
        assert dr.status_code == 200
        assert dr.json()["success"] is True

        # Confirm removal
        lst2 = client.get(f"{BASE}/api/card-offers?branch=amritsar", timeout=15)
        ids2 = [c["id"] for c in lst2.json()]
        assert new_id not in ids2


class TestAdminContactInfoUpdate:
    def test_update_whatsapp_and_persist(self, client, auth_client):
        # Get current
        cur = client.get(f"{BASE}/api/contact-info", timeout=15).json()
        original = cur.get("whatsapp_number", "917710661100")

        temp = "919999900001"
        payload = dict(cur)
        payload["whatsapp_number"] = temp
        upd = auth_client.put(f"{BASE}/api/admin/contact-info", json=payload, timeout=15)
        assert upd.status_code == 200, upd.text
        assert upd.json()["whatsapp_number"] == temp

        # Verify public GET reflects change
        pub = client.get(f"{BASE}/api/contact-info", timeout=15).json()
        assert pub["whatsapp_number"] == temp

        # Restore
        payload["whatsapp_number"] = original
        auth_client.put(f"{BASE}/api/admin/contact-info", json=payload, timeout=15)
        restored = client.get(f"{BASE}/api/contact-info", timeout=15).json()
        assert restored["whatsapp_number"] == original


class TestAdminSubmissions:
    def test_bookings_submissions(self, auth_client):
        r = auth_client.get(f"{BASE}/api/admin/submissions/bookings", timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_unknown_submission_type_returns_404(self, auth_client):
        r = auth_client.get(f"{BASE}/api/admin/submissions/unknown_kind", timeout=15)
        assert r.status_code == 404


# ---------- Public form regression ----------
class TestPublicForms:
    def test_booking(self, client):
        uniq = uuid.uuid4().hex[:8]
        payload = {
            "name": f"TEST_{uniq}",
            "mobile": "9876543210",
            "email": f"t_{uniq}@example.com",
            "booking_type": "Group",
            "branch": "Pune",
            "preferred_date": "2026-05-10",
            "preferred_time": "17:00",
            "guests": 6,
            "special_requirements": "",
        }
        r = client.post(f"{BASE}/api/bookings", json=payload, timeout=15)
        assert r.status_code == 201
        assert r.json()["success"] is True

    def test_franchise(self, client):
        r = client.post(f"{BASE}/api/franchise-enquiries", json={
            "name": "TEST_Franchise",
            "email": "franchise_test@example.com",
            "mobile": "9876543210",
            "city": "Delhi",
            "investment_range": "1-2 Cr",
            "space_available": "5000 sqft",
            "message": "test",
        }, timeout=15)
        assert r.status_code == 201
        assert r.json()["success"] is True

    def test_career(self, client):
        r = client.post(f"{BASE}/api/careers", json={
            "name": "TEST_Career",
            "email": "career_test@example.com",
            "mobile": "9876543210",
            "position": "Manager",
            "branch": "Pune",
            "experience": "3 years",
        }, timeout=15)
        assert r.status_code == 201

    def test_contact_msg(self, client):
        r = client.post(f"{BASE}/api/contact", json={
            "name": "TEST_Contact",
            "email": "contact_test@example.com",
            "subject": "Test",
            "message": "test message",
        }, timeout=15)
        assert r.status_code == 201


# ---------- Existing endpoints regression ----------
class TestGamesOffersUpcoming:
    def test_games(self, client):
        r = client.get(f"{BASE}/api/games", timeout=15)
        assert r.status_code == 200
        assert len(r.json()) >= 8

    def test_offers(self, client):
        r = client.get(f"{BASE}/api/offers", timeout=15)
        assert r.status_code == 200
        assert len(r.json()) >= 4

    def test_upcoming(self, client):
        r = client.get(f"{BASE}/api/upcoming-stores", timeout=15)
        assert r.status_code == 200
        assert len(r.json()) >= 3

    def test_testimonials(self, client):
        r = client.get(f"{BASE}/api/testimonials", timeout=15)
        assert r.status_code == 200
        assert len(r.json()) >= 4
