"""Sign-up, team roles and invites, platform admin (the real app)."""
import uuid

from app.core.config import settings


def _signup(c, email, password="secret123", name=None):
    return c.post("/api/auth/signup", json={"email": email, "password": password, "full_name": name})


def _login(c, email, password="secret123"):
    r = c.post("/api/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _email():
    return f"t{uuid.uuid4().hex[:10]}@test.example"


def test_signup_rules_and_gstin(client):
    assert _signup(client, _email(), "short1").status_code == 422
    assert _signup(client, _email(), "nodigitshere").status_code == 422
    em = _email()
    assert _signup(client, em.upper(), name="Asha").status_code == 201
    assert _signup(client, em).status_code == 400  # same email, other case
    h = _login(client, em.upper())
    r = client.post("/api/businesses", json={"name": "GST Co", "gstin": "29abcde1234f1z5", "country": "India"}, headers=h)
    assert r.status_code == 201 and r.json()["gstin"] == "29ABCDE1234F1Z5" and r.json()["my_role"] == "owner"
    assert client.get("/api/businesses", headers=h).json()[0]["my_role"] == "owner"


def test_invite_roles_and_viewer(api):
    c = api.c
    # a new person: invite link, then sign up with that email -> in the team
    em = _email()
    r = api.post("/team/invites", json={"email": em.upper(), "role": "accountant"})
    assert r.status_code == 201 and not r.json()["added"], r.text
    token = r.json()["invite"]["token"]
    info = c.get(f"/api/invites/{token}").json()
    assert info["role"] == "accountant" and info["has_account"] is False
    assert _signup(c, em).status_code == 201
    h2 = _login(c, em)
    assert [b["my_role"] for b in c.get("/api/businesses", headers=h2).json()] == ["accountant"]
    assert c.get(f"{api.base}/team", headers=h2).status_code == 403  # accountants don't manage the team
    assert c.post(f"{api.base}/customers", json={"name": "X"}, headers=h2).status_code == 201

    # someone with an account: added straight away; a viewer can't change anything
    v = _email(); _signup(c, v)
    assert api.post("/team/invites", json={"email": v, "role": "viewer"}).json()["added"] is True
    hv = _login(c, v)
    assert c.get(f"{api.base}/customers", headers=hv).status_code == 200
    r = c.post(f"{api.base}/customers", json={"name": "Y"}, headers=hv)
    assert r.status_code == 403 and "view-only" in r.json()["detail"]
    assert c.post(f"{api.base}/activity/opened", headers=hv).status_code == 204

    team = api.get("/team").json()
    assert [m["role"] for m in team["members"]] == ["owner", "accountant", "viewer"]
    owner_id, vid = team["members"][0]["user_id"], team["members"][2]["user_id"]
    assert api.patch(f"/team/members/{owner_id}", json={"role": "viewer"}).status_code == 403
    assert api.patch(f"/team/members/{vid}", json={"role": "owner"}).status_code == 422
    assert api.patch(f"/team/members/{vid}", json={"role": "accountant"}).status_code == 200
    assert api.get(f"/activity?user={owner_id}").status_code == 200
    assert api.get(f"/team/members/{vid}").json()["role"] == "accountant"
    assert api.delete(f"/team/members/{vid}").status_code == 204
    assert c.get(f"{api.base}/customers", headers=hv).status_code == 404


def test_lockout_and_platform_admin(client, monkeypatch):
    em = _email(); _signup(client, em)
    for _ in range(5):
        assert client.post("/api/auth/login", data={"username": em, "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", data={"username": em, "password": "secret123"}).status_code == 429
    from app.api import auth
    auth._fails.clear()

    boss = _email(); _signup(client, boss)
    monkeypatch.setattr(settings, "platform_admin_emails", boss)
    hb = _login(client, boss)
    assert client.get("/api/auth/me", headers=hb).json()["is_platform_admin"] is True
    h = _login(client, em)
    assert client.get("/api/admin/overview", headers=h).status_code == 404
    ov = client.get("/api/admin/overview", headers=hb).json()
    assert ov["accounts"] >= 2 and len(ov["signups_by_week"]) == 10
    assert client.get("/api/admin/businesses", headers=hb).status_code == 200
    uid = next(u["id"] for u in client.get("/api/admin/users", headers=hb).json() if u["email"] == em)
    assert client.post(f"/api/admin/users/{uid}/suspend", headers=hb).status_code == 200
    assert client.get("/api/auth/me", headers=h).status_code == 401
    assert client.post("/api/auth/login", data={"username": em, "password": "secret123"}).status_code == 403
    assert client.post(f"/api/admin/users/{uid}/restore", headers=hb).status_code == 200
    _login(client, em)
    assert any("paused the account" in e["text"] for e in client.get("/api/admin/events", headers=hb).json())
