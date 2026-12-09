from huey import crontab
from huey.contrib.djhuey import db_periodic_task

from .assistant_sessions import purge_old_sessions


@db_periodic_task(crontab(hour="3", minute="30"))
def purge_assistant_sessions():
    """Daily: delete assistant sessions older than the retention period."""
    return purge_old_sessions()
