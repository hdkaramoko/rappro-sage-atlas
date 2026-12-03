"""Empreinte calculée pendant la réception, sans seconde lecture dans HTTP."""

import hashlib
import logging
import time

from django.core.files.uploadhandler import TemporaryFileUploadHandler
from .metrics import peak_rss_bytes


class HashedTemporaryFileUploadHandler(TemporaryFileUploadHandler):
    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self.digest = hashlib.sha256()
        self.started = time.perf_counter()

    def receive_data_chunk(self, raw_data, start):
        self.digest.update(raw_data)
        return super().receive_data_chunk(raw_data, start)

    def file_complete(self, file_size):
        uploaded = super().file_complete(file_size)
        uploaded.sha256 = self.digest.hexdigest()
        logging.getLogger("imports_app.metrics").info(
            "import_upload_receive bytes=%s seconds=%.3f sha256=%s peak_rss_bytes=%s",
            file_size, time.perf_counter() - self.started, uploaded.sha256, peak_rss_bytes(),
        )
        return uploaded
