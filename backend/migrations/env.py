from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings, sqlalchemy_url
from app.db.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def include_name(name, type_, parent_names) -> bool:
    """Keep autogenerate away from objects the models don't describe."""
    if type_ == "table":
        return not name.startswith("procrastinate_")
    if type_ == "index" and name is not None:
        # Created at runtime, one per index version.
        return not name.startswith("chunks_hnsw_")
    return True


if context.is_offline_mode():
    raise SystemExit("Offline mode (--sql) is not supported.")

# Tests pass their own URL through config.attributes.
database_url = config.attributes.get("database_url") or get_settings().database_url
engine = create_engine(sqlalchemy_url(database_url), poolclass=pool.NullPool)

with engine.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_name=include_name,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()
