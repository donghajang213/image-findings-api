CREATE TABLE IF NOT EXISTS findings (
    image_digest TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    severity TEXT NOT NULL,
    PRIMARY KEY (image_digest, finding_id)
);
