"""Pluggable object storage abstraction — S3/MinIO for prod, in-memory for tests."""

from __future__ import annotations

import logging
import os
import uuid
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class StorageBackend(ABC):
    """Abstract storage interface for XML profile files."""

    @abstractmethod
    def upload(self, key: str, data: bytes, content_type: str = "application/xml") -> str:
        """Upload data and return the key."""

    @abstractmethod
    def download(self, key: str) -> bytes:
        """Download data by key. Raises KeyError if not found."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete data by key."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Check if a key exists."""

    def generate_key(self, filename: str) -> str:
        """Generate a unique storage key for a file."""
        ext = os.path.splitext(filename)[1] if filename else ".xml"
        return f"profiles/{uuid.uuid4().hex}{ext}"


class S3Storage(StorageBackend):
    """S3/MinIO-backed storage."""

    def __init__(
        self,
        bucket: str,
        endpoint_url: str | None = None,
        region_name: str = "us-east-1",
    ) -> None:
        import boto3

        kwargs: dict = {"region_name": region_name}
        if endpoint_url:
            kwargs["endpoint_url"] = endpoint_url
        self._client = boto3.client("s3", **kwargs)
        self._bucket = bucket
        # Ensure bucket exists
        try:
            self._client.head_bucket(Bucket=bucket)
        except Exception:
            try:
                self._client.create_bucket(Bucket=bucket)
                logger.info("Created S3 bucket: %s", bucket)
            except Exception:
                logger.warning("Could not verify/create bucket %s", bucket)

    def upload(self, key: str, data: bytes, content_type: str = "application/xml") -> str:
        self._client.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        return key

    def download(self, key: str) -> bytes:
        try:
            resp = self._client.get_object(Bucket=self._bucket, Key=key)
            return resp["Body"].read()
        except self._client.exceptions.NoSuchKey:
            raise KeyError(f"Object not found: {key}")

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
            return True
        except Exception:
            return False


class InMemoryStorage(StorageBackend):
    """In-memory storage for testing."""

    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    def upload(self, key: str, data: bytes, content_type: str = "application/xml") -> str:
        self._data[key] = data
        return key

    def download(self, key: str) -> bytes:
        if key not in self._data:
            raise KeyError(f"Object not found: {key}")
        return self._data[key]

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

    def exists(self, key: str) -> bool:
        return key in self._data


# ── Singleton factory ────────────────────────────────────────────────

_storage: StorageBackend | None = None


def get_storage() -> StorageBackend:
    """Return the configured storage backend (singleton)."""
    global _storage
    if _storage is not None:
        return _storage

    endpoint = os.environ.get("S3_ENDPOINT")
    bucket = os.environ.get("S3_BUCKET", "simulata-profiles")

    if endpoint:
        logger.info("Using S3 storage: endpoint=%s bucket=%s", endpoint, bucket)
        _storage = S3Storage(bucket=bucket, endpoint_url=endpoint)
    else:
        logger.warning("No S3_ENDPOINT configured — using in-memory storage")
        _storage = InMemoryStorage()

    return _storage


def set_storage(backend: StorageBackend) -> None:
    """Override the storage backend (for tests)."""
    global _storage
    _storage = backend
