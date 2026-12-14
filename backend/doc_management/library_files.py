"""Library uploads indexed in Gemini File Search, like evidence files.

An upload is kept until the background task has sent it to the File Search
store; the store's document ids are then saved on its ``LibraryFile`` and the
kept copy is deleted. Retrieval (``rag``) filters the store by the
``library_file_id`` metadata written here.
"""

from __future__ import annotations

import hashlib
import os
import tempfile

import structlog
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

logger = structlog.get_logger(__name__)

STORAGE_DIR = "draft-library"


def _hash(upload) -> str:
    digest = hashlib.sha256()
    upload.seek(0)
    for chunk in iter(lambda: upload.read(1024 * 1024), b""):
        digest.update(chunk)
    upload.seek(0)
    return digest.hexdigest()


def register_upload(upload, user, folder=None):
    """A new LibraryFile for this upload, sent to File Search in the
    background. Every upload is indexed, even a file uploaded before.
    Returns None when File Search is not configured or anything fails: the
    upload still works as before, from its extracted text."""
    try:
        file_hash = _hash(upload)
        name = os.path.basename(getattr(upload, "name", "") or "file")[:300]

        def read():
            upload.seek(0)
            data = upload.read()
            upload.seek(0)
            return data

        return _register(file_hash, name, read, user, folder, reuse=False)
    except Exception:
        logger.exception("library file could not be registered for File Search")
        return None


def register_text(name, text, user, folder=None):
    """Index an upload known only by its extracted text (uploaded before
    library files were indexed, or a text file read in the browser): its text
    is sent to File Search as a .txt file."""
    try:
        data = (text or "").encode("utf-8")
        if not data.strip():
            return None
        base = os.path.splitext(os.path.basename(name or "file"))[0][:290] or "file"
        return _register(
            hashlib.sha256(data).hexdigest(), f"{base}.txt", lambda: data, user, folder
        )
    except Exception:
        logger.exception("library text could not be registered for File Search")
        return None


def text_hash(text) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _register(file_hash, name, read, user, folder, reuse=True):
    """reuse: keep an index already made from the same content (the text of an
    older upload is indexed once, not on every library save)."""
    from core.gemini_file_search import GEMINI_ENABLED

    from .models import LibraryFile

    if not GEMINI_ENABLED or not getattr(user, "is_authenticated", False):
        return None
    library_file = (
        LibraryFile.objects.filter(uploaded_by=user, file_hash=file_hash)
        .order_by("-created_at")
        .first()
        if reuse
        else None
    ) or LibraryFile.objects.create(
        uploaded_by=user, file_hash=file_hash, file_name=name, folder=folder
    )
    if library_file.upload_status in (
        LibraryFile.UploadStatus.INDEXED,
        LibraryFile.UploadStatus.UPLOADING,
    ) or (
        library_file.upload_status == LibraryFile.UploadStatus.PENDING
        and library_file.stored_path
    ):
        return library_file
    ext = os.path.splitext(name)[1].lower()[:10]
    library_file.stored_path = default_storage.save(
        f"{STORAGE_DIR}/{library_file.id}{ext}", ContentFile(read())
    )
    library_file.upload_status = LibraryFile.UploadStatus.PENDING
    library_file.error_message = ""
    library_file.save(
        update_fields=["stored_path", "upload_status", "error_message", "updated_at"]
    )
    from .tasks import upload_library_file

    upload_library_file(str(library_file.id))
    return library_file


def upload_to_file_search(library_file) -> str:
    """Send the kept upload to the File Search store and save its document
    ids (the background task). Returns the resulting status."""
    from core.gemini_file_search import get_gemini_client

    from .models import LibraryFile

    status = LibraryFile.UploadStatus
    if library_file.is_indexed():
        return library_file.upload_status
    if not library_file.stored_path or not default_storage.exists(
        library_file.stored_path
    ):
        library_file.upload_status = status.FAILED
        library_file.error_message = "The uploaded file is no longer available."
        library_file.save(update_fields=["upload_status", "error_message", "updated_at"])
        return library_file.upload_status
    client = get_gemini_client()
    if client is None or not client.store_name:
        library_file.upload_status = status.FAILED
        library_file.error_message = "Gemini File Search is not configured."
        library_file.save(update_fields=["upload_status", "error_message", "updated_at"])
        return library_file.upload_status

    library_file.upload_status = status.UPLOADING
    library_file.save(update_fields=["upload_status", "updated_at"])
    ext = os.path.splitext(library_file.stored_path)[1]
    tmp_path = None
    try:
        with default_storage.open(library_file.stored_path, "rb") as source:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    tmp.write(chunk)
                tmp_path = tmp.name
        result = client.upload_evidence_file_and_wait(
            tmp_path,
            library_file.file_name,
            custom_metadata={
                "library_file_id": str(library_file.id),
                "folder_id": str(library_file.folder_id or ""),
            },
        )
    except Exception as e:
        logger.exception("library file upload to File Search failed")
        result = {"status": "failed", "error": str(e)}
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    if result.get("status") == "completed" and result.get("gemini_document_id"):
        library_file.upload_status = status.INDEXED
        library_file.gemini_document_id = result["gemini_document_id"]
        library_file.gemini_document_ids = result.get("gemini_document_ids") or [
            result["gemini_document_id"]
        ]
        library_file.gemini_store_id = result.get("gemini_store_id") or ""
        library_file.chunk_count = result.get("chunk_count") or 1
        library_file.error_message = ""
        try:
            default_storage.delete(library_file.stored_path)
        except Exception:
            logger.warning("kept library upload could not be deleted")
        library_file.stored_path = ""
    else:
        library_file.upload_status = status.FAILED
        library_file.error_message = str(
            result.get("error") or result.get("status") or "Upload failed."
        )[:500]
    library_file.save()
    return library_file.upload_status


def payload(library_file) -> dict:
    if library_file is None:
        return {"file": None, "file_status": None}
    return {"file": str(library_file.id), "file_status": library_file.upload_status}
