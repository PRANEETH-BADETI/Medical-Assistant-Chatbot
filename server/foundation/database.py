import os
import re

from sqlalchemy import create_engine, event


def create_database_engine(url, **options):
    # Background tools must enforce db.info['patient_id'] just like the API.
    # Register this invariant even when callers do not import server.main.
    from . import profiles  # noqa: F401
    engine = create_engine(url, **options)
    schema = os.getenv("VITAAI_DB_SCHEMA")
    if not schema:
        return engine
    if engine.dialect.name != "postgresql" or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", schema):
        raise ValueError("VITAAI_DB_SCHEMA requires PostgreSQL and a valid schema name")

    @event.listens_for(engine, "connect", insert=True)
    def set_schema(connection, record):
        # The dialect must see the right default schema on its first connection.
        autocommit = connection.autocommit
        connection.autocommit = True
        try:
            with connection.cursor() as cursor:
                cursor.execute(f'SET SESSION search_path TO "{schema}", extensions')
                cursor.execute("SELECT current_schema()")
                if cursor.fetchone()[0] != schema:
                    raise ValueError("VitaAI database schema is unavailable")
        finally:
            connection.autocommit = autocommit

    return engine
