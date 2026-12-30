"""Files and the work queue: Azure Blob Storage and Queue Storage, or a local folder without a queue."""
import json
from functools import lru_cache
from pathlib import Path

from . import config


@lru_cache
def _credential():
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential()


@lru_cache
def _blobs():
    from azure.storage.blob import BlobServiceClient
    return BlobServiceClient(f"https://{config.STORAGE_ACCOUNT}.blob.core.windows.net", credential=_credential())


@lru_cache
def queue():
    from azure.storage.queue import QueueClient
    return QueueClient(f"https://{config.STORAGE_ACCOUNT}.queue.core.windows.net", config.QUEUE_NAME, credential=_credential())


def save(path, data):
    """path = '<container>/<name>', for example 'invoices/ab12.pdf'."""
    if config.STORAGE_ACCOUNT:
        container, name = path.split("/", 1)
        _blobs().get_blob_client(container, name).upload_blob(data, overwrite=True)
    else:
        target = Path(config.LOCAL_FILES, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def load(path):
    if config.STORAGE_ACCOUNT:
        container, name = path.split("/", 1)
        return _blobs().get_blob_client(container, name).download_blob().readall()
    return Path(config.LOCAL_FILES, path).read_bytes()


def names(container):
    if config.STORAGE_ACCOUNT:
        return sorted(b.name for b in _blobs().get_container_client(container).list_blobs())
    return sorted(p.name for p in Path(config.LOCAL_FILES, container).glob("*.pdf"))


def send_to_queue(document_id):
    queue().send_message(json.dumps({"document_id": document_id}))
