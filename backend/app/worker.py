"""Background jobs. Run with: procrastinate --app=app.worker.app worker --concurrency 4"""

import logging

from procrastinate import App, JobContext, PsycopgConnector

from app.config import get_settings

logger = logging.getLogger(__name__)

app = App(
    connector=PsycopgConnector(conninfo=get_settings().database_url),
    import_paths=["app.documents.tasks"],
)


@app.periodic(cron="* * * * *")
@app.task(queueing_lock="retry_stalled_jobs", pass_context=True)
async def retry_stalled_jobs(context: JobContext, timestamp: int) -> None:
    """Restart jobs whose worker died, for example when its container was replaced."""
    for job in await app.job_manager.get_stalled_jobs():
        logger.warning("restarting stalled job %s", job.id)
        await app.job_manager.retry_job(job)


@app.periodic(cron="0 3 * * *")
@app.task(queueing_lock="remove_old_jobs", pass_context=True)
async def remove_old_jobs(context: JobContext, timestamp: int) -> None:
    await app.job_manager.delete_old_jobs(nb_hours=72)
