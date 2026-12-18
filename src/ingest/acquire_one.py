from curses import raw
import hashlib
import shutil
import sys
from pathlib import Path

from db.client import connect

ROOT = Path(__file__).resolve().parents[2]
pdf_path = Path(sys.argv[1])
pdf = pdf_path.read_bytes()

digest = hashlib.sha256(pdf).hexdigest()

raw_path = ROOT / "data" / "raw"  / digest

raw_path.parent.mkdir(parents=True, exist_ok=True)

if not raw_path.exists():
    shutil.copy(pdf_path, raw_path)

doc_id = "NIST SP 800-12r1"
source = "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-12r1.pdf"

with connect() as conn: 
    conn.execute(
        """
        INSERT INTO documents (id, source_url, version, content_hash, title, raw_path)
        VALUES (%s, %s, 1, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET source_url = EXCLUDED.source_url,
            content_hash = EXCLUDED.content_hash,
            raw_path = EXCLUDED.raw_path
        """,
        (doc_id, source, digest, doc_id, str(raw_path)),
    )
    conn.commit()

print("sha256:", digest)
print("saved:", raw_path)
