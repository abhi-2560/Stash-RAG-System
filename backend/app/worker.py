"""Background jobs. Run with: procrastinate --app=app.worker.app worker"""

from procrastinate import App, PsycopgConnector

from app.config import get_settings

app = App(
    connector=PsycopgConnector(conninfo=get_settings().database_url),
    import_paths=[],  # add modules that define tasks, e.g. "app.documents.tasks"
)
