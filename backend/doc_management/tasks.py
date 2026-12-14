from huey import crontab
from huey.contrib.djhuey import db_periodic_task, db_task

from .assistant_sessions import purge_old_sessions


@db_periodic_task(crontab(hour="3", minute="30"))
def purge_assistant_sessions():
    """Daily: delete assistant sessions older than the retention period."""
    return purge_old_sessions()



@db_task()
def upload_library_file(library_file_id: str):
    """Index a library upload in Gemini File Search (like an evidence file)."""
    from . import library_files
    from .models import LibraryFile

    library_file = LibraryFile.objects.filter(id=library_file_id).first()
    if library_file is None:
        return None
    return library_files.upload_to_file_search(library_file)
