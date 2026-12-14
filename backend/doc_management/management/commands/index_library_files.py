"""Send waiting library uploads to Gemini File Search.

Uploads are normally sent by the background worker (huey). This runs the same
step directly: for a server whose worker was down, or locally without one.

    poetry run python manage.py index_library_files [--failed]
"""

from django.core.management.base import BaseCommand

from doc_management import library_files
from doc_management.models import LibraryFile


class Command(BaseCommand):
    help = "Index pending (and, with --failed, failed) library uploads in File Search."

    def add_arguments(self, parser):
        parser.add_argument(
            "--failed", action="store_true", help="Also retry uploads that failed."
        )

    def handle(self, *args, **options):
        statuses = [LibraryFile.UploadStatus.PENDING]
        if options["failed"]:
            statuses.append(LibraryFile.UploadStatus.FAILED)
        files = LibraryFile.objects.filter(upload_status__in=statuses).exclude(
            stored_path=""
        )
        done = 0
        for library_file in files:
            status = library_files.upload_to_file_search(library_file)
            done += status == LibraryFile.UploadStatus.INDEXED
            self.stdout.write(f"{library_file.id}: {status}")
        self.stdout.write(self.style.SUCCESS(f"Done: {done} indexed."))
