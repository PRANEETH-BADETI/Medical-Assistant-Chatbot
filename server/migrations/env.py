import os

from alembic import context
from sqlalchemy import pool

from server.foundation.assistant_models import Vector
from server.foundation.database import create_database_engine
from server.foundation.models import Base


def run():
    url = os.environ["DATABASE_URL"]
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_database_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        if connection.dialect.name == "postgresql":
            connection.dialect.ischema_names = {**connection.dialect.ischema_names, "vector": Vector}
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
