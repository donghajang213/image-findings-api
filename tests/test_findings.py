import os
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

from main import app


def test_findings_are_updated_and_listed_by_image():
    digest = f"sha256:{uuid4().hex}{uuid4().hex}"
    first = {"image_digest": digest, "finding_id": "DEMO-001", "severity": "HIGH"}
    updated = {**first, "severity": "MEDIUM"}
    second = {**first, "finding_id": "DEMO-002"}

    try:
        with TestClient(app) as client:
            for finding in (first, updated, second):
                response = client.post("/findings", json=finding)
                assert response.status_code == 200, response.text

            response = client.get("/findings", params={"image_digest": digest})
            assert response.status_code == 200, response.text
            assert response.json() == [updated, second]
    finally:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            conn.execute("DELETE FROM findings WHERE image_digest = %s", (digest,))
