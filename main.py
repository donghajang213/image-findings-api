import os
import psycopg
from prometheus_fastapi_instrumentator import Instrumentator
from psycopg.rows import dict_row
from typing import Literal

from fastapi import FastAPI, Query
from pydantic import BaseModel, Field

app = FastAPI(title="Image Findings API")
Instrumentator().instrument(app).expose(app)

DIGEST_PATTERN = r"^sha256:[0-9a-f]{64}$"


class Finding(BaseModel):
    image_digest: str = Field(pattern=DIGEST_PATTERN)
    finding_id: str = Field(min_length=1)
    severity: Literal["UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/findings", response_model=Finding)
def save_finding(finding: Finding):
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute(
                """
                INSERT INTO findings (image_digest, finding_id, severity)
                VALUES (%s, %s, %s)
                ON CONFLICT (image_digest, finding_id)
                DO UPDATE SET severity = EXCLUDED.severity
                """,
                (finding.image_digest, finding.finding_id, finding.severity),
        )
    return finding

@app.get("/findings", response_model=list[Finding])
def list_findings(image_digest: str = Query(pattern=DIGEST_PATTERN)):
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        return conn.execute(
                """
                SELECT image_digest, finding_id, severity
                FROM findings
                WHERE image_digest = %s
                ORDER BY finding_id
                """,
                (image_digest,),
        ).fetchall()
