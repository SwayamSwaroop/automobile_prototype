"""
Declarative base and schema definition for the RAG module's database tables.

What this does
--------------
Every RAG ORM model inherits from the ``Base`` defined here. All tables live in
a dedicated ``rag_core`` PostgreSQL schema.

Why it exists
-------------
Namespacing our tables under their own schema keeps them cleanly separated from
tables owned by other services, so multiple schemas can coexist in one database
without a naming clash, and standard tooling (Alembic) manages them as usual.
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import declarative_base

# Dedicated PostgreSQL schema that owns every table in this application.
RAG_DATABASE_SCHEMA = "rag_core"

# Shared metadata pinned to the schema above. Alembic reads this to know which
# tables to create/alter.
metadata = MetaData(schema=RAG_DATABASE_SCHEMA)

# Base class for every RAG SQLAlchemy model.
Base = declarative_base(metadata=metadata)
