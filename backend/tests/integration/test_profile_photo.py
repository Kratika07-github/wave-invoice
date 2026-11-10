"""Profile photo on the account button: upload, read back, replace, remove; only your own."""
import base64

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def test_photo_upload_read_remove(api, client):
    me = client.get("/api/auth/me", headers=api.h).json()
    assert me["has_photo"] is False and me["photo_version"] is None
    assert client.get("/api/auth/me/photo", headers=api.h).status_code == 404
    r = client.post("/api/auth/me/photo", headers=api.h, files={"file": ("me.png", PNG, "image/png")})
    assert r.status_code == 200, r.text
    assert r.json()["has_photo"] is True and r.json()["photo_version"]
    r = client.get("/api/auth/me/photo", headers=api.h)
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
    assert client.get("/api/auth/me", headers=api.h).json()["has_photo"] is True
    # replace
    r = client.post("/api/auth/me/photo", headers=api.h, files={"file": ("me.jpg", b"\xff\xd8\xff" + b"0" * 50, "image/jpeg")})
    assert r.status_code == 200 and client.get("/api/auth/me/photo", headers=api.h).headers["content-type"] == "image/jpeg"
    # remove
    r = client.delete("/api/auth/me/photo", headers=api.h)
    assert r.status_code == 200 and r.json()["has_photo"] is False
    assert client.get("/api/auth/me/photo", headers=api.h).status_code == 404


def test_photo_checks(api, client):
    r = client.post("/api/auth/me/photo", headers=api.h, files={"file": ("a.pdf", b"%PDF-1", "application/pdf")})
    assert r.status_code == 400 and "JPG" in r.json()["detail"]
    r = client.post("/api/auth/me/photo", headers=api.h, files={"file": ("big.png", b"0" * (2 * 1024 * 1024 + 1), "image/png")})
    assert r.status_code == 400 and "2 MB" in r.json()["detail"]
    assert client.get("/api/auth/me/photo").status_code == 401  # needs sign-in
    assert client.post("/api/auth/me/photo", files={"file": ("me.png", PNG, "image/png")}).status_code == 401


def test_photo_is_per_user(client):
    from conftest import Api
    a, b = Api(client), Api(client)
    client.post("/api/auth/me/photo", headers=a.h, files={"file": ("me.png", PNG, "image/png")})
    assert client.get("/api/auth/me/photo", headers=b.h).status_code == 404
    assert client.get("/api/auth/me", headers=b.h).json()["has_photo"] is False
