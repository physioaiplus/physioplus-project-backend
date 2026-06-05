import logging
import os
from typing import Optional, Tuple

from google.cloud import storage

logger = logging.getLogger("uvicorn")

DEFAULT_BUCKET_NAME = os.getenv("GCS_BUCKET_NAME", "physioplus-assets")
RESULTS_BUCKET_NAME = os.getenv("GCS_RESULTS_BUCKET_NAME", DEFAULT_BUCKET_NAME)
INPUT_BUCKET_NAME = os.getenv("GCS_INPUT_BUCKET_NAME", RESULTS_BUCKET_NAME)


storage_client = storage.Client()


def _get_bucket(bucket_name: str):
    return storage_client.bucket(bucket_name)


def parse_gs_uri(uri: str) -> Optional[Tuple[str, str]]:
    if not isinstance(uri, str) or not uri.startswith("gs://"):
        return None

    remainder = uri[5:]
    if "/" not in remainder:
        return None

    bucket_name, blob_name = remainder.split("/", 1)
    if not bucket_name or not blob_name:
        return None

    return bucket_name, blob_name


def upload_file(file_obj, destination_blob_name: str, content_type: str = "video/webm") -> str:
    """
    Uploads a file object to the configured raw-input bucket.
    Returns the gs:// URI.
    """
    try:
        bucket = _get_bucket(INPUT_BUCKET_NAME)
        blob = bucket.blob(destination_blob_name)

        file_obj.seek(0)
        blob.upload_from_file(file_obj, content_type=content_type)

        return f"gs://{INPUT_BUCKET_NAME}/{destination_blob_name}"
    except Exception as e:
        logger.error("GCS Upload Failed: %s", e)
        raise e


def delete_gs_uri(uri: str) -> bool:
    """Deletes a `gs://` object, regardless of which configured bucket it belongs to."""
    parsed = parse_gs_uri(uri)
    if not parsed:
        return False

    bucket_name, blob_name = parsed

    try:
        bucket = _get_bucket(bucket_name)
        blob = bucket.blob(blob_name)
        if not blob.exists():
            return False
        blob.delete()
        return True
    except Exception as e:
        logger.warning("GCS delete failed for %s: %s", uri, e)
        return False
