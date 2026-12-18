from FlagEmbedding import BGEM3FlagModel
from psycopg.types.json import Jsonb

from db.client import connect

doc_id = "NIST SP 800-12r1"
model = BGEM3FlagModel("BAAI/bge-m3", use_fp16=False)
version = 1

with connect() as conn:
    rows = conn.execute(
        "SELECT id, text from chunks where document_id = %s and version = %s",
        (doc_id, version),
    ).fetchall()

    ids = [row[0] for row in rows]
    texts = [row[1] for row in rows]

    print("embedding:", len(ids), "chunks")
    output = model.encode(
        texts,
        batch_size=8,
        return_dense=True,
        return_sparse=True,
        return_colbert_vecs=False,
    )

    sparse_rows = model.convert_id_to_token(output["lexical_weights"])

    for chunk_id, dense, weights in zip(ids, output["dense_vecs"], sparse_rows):
        conn.execute(
            "UPDATE chunks SET embedding = %s, sparse = %s WHERE id = %s",
            (
                dense.tolist(),
                Jsonb({token: float(value) for token, value in weights.items()}),
                chunk_id,
            ),
        )

print("embedded:", len(ids), "chunks")


