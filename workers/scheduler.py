from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import Settings


def create_scheduler(settings: Settings) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=settings.app_timezone)
    scheduler.configure(
        job_defaults={
            "coalesce": True,
            "max_instances": settings.scheduler_max_instances,
            "misfire_grace_time": 60,
        }
    )
    # Add migrated jobs here only after each job is idempotent and safe to run alongside PHP.
    return scheduler


async def healthcheck_job() -> None:
    """Scheduler wiring smoke test; replace with durable domain jobs."""
    return None
