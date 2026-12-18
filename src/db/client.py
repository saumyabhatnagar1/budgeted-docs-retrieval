import os
import psycopg
from pgvector.psycopg import register_vector

def connect() -> psycopg.Connection:
    conn = psycopg.connect(os.environ.get("DATABASE_URL") or "dbname=budgeted_docs") 
    register_vector(conn)
    return conn