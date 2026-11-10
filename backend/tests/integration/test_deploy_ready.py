"""Things that matter on a host without a permanent disk (Render free)."""
import os
import uuid

from app.core.config import Settings


def test_postgres_scheme_is_accepted():
    s = Settings(database_url="postgres://u:p@h:5432/db")
    assert s.database_url == "postgresql://u:p@h:5432/db"
    assert Settings(database_url="postgresql+psycopg://x@h/db").database_url == "postgresql+psycopg://x@h/db"


def _png():
    import base64
    return base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def test_missing_document_file_is_a_clear_404(api):
    cid = api.customer()
    files = [("files", ("notes.txt", b"Consultant Priya Nair rate 70 per hour"))]
    r = api.post(f"/customers/{cid}/documents", files=files)
    assert r.status_code == 201, r.text
    doc = r.json()["uploaded"][0]
    assert api.get(f"/customers/{cid}/documents/{doc['id']}/file").status_code == 200
    from app.db.session import SessionLocal
    from app.models.customer_document import CustomerDocument
    db = SessionLocal()
    path = db.get(CustomerDocument, uuid.UUID(doc["id"])).file_path
    db.close()
    os.remove(path)  # as after a restart on Render free
    r = api.get(f"/customers/{cid}/documents/{doc['id']}/file")
    assert r.status_code == 404 and "upload it again" in r.text


def test_missing_logo_is_forgotten(client, api):
    r = client.post(f"/api/businesses/{api.biz}/logo", headers=api.h, files={"file": ("l.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/businesses/{api.biz}/logo").status_code == 200
    from app.db.session import SessionLocal
    from app.models.business import Business
    db = SessionLocal()
    os.remove(db.get(Business, uuid.UUID(str(api.biz))).logo_url)
    db.close()
    assert client.get(f"/api/businesses/{api.biz}/logo").status_code == 404
    db = SessionLocal()
    assert db.get(Business, uuid.UUID(str(api.biz))).logo_url is None
    db.close()


def test_document_whose_file_is_gone_fails_clearly(api):
    cid = api.customer()
    files = [("files", ("po.txt", b"Purchase order"))]
    doc = api.post(f"/customers/{cid}/documents", files=files).json()
    doc = doc["uploaded"][0]
    from app.core.document_pipeline import process_document
    from app.db.session import SessionLocal
    from app.models.customer_document import CustomerDocument
    db = SessionLocal()
    d = db.get(CustomerDocument, uuid.UUID(doc["id"]))
    os.remove(d.file_path)
    db.close()
    process_document(uuid.UUID(doc["id"]))
    db = SessionLocal()
    d = db.get(CustomerDocument, uuid.UUID(doc["id"]))
    assert d.status == "failed" and "upload it again" in d.error
    db.close()
