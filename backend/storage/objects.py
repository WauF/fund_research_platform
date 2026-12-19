"""S3-compatible object storage (SeaweedFS in docker compose): the raw PDFs, OCR text, snapshots."""

from functools import cache
from typing import BinaryIO

import boto3
from botocore.response import StreamingBody

from app.config import get_settings


class MissingObject(LookupError):
    """No object under this key: a document row points to a file that is not in the bucket."""


class ObjectStore:
    def __init__(self, client, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def put(self, key: str, body: BinaryIO, content_type: str) -> None:
        self.client.upload_fileobj(body, self.bucket, key, ExtraArgs={"ContentType": content_type})

    def open(self, key: str) -> tuple[StreamingBody, int]:
        """The object's body, read as a stream (never whole into memory), and its size in bytes."""
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.NoSuchKey:
            raise MissingObject(key) from None
        return obj["Body"], obj["ContentLength"]

    def keys(self, prefix: str) -> list[str]:
        """Every key under prefix, in key order."""
        found: list[str] = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            found.extend(item["Key"] for item in page.get("Contents", []))
        return sorted(found)


@cache
def get_object_store() -> ObjectStore:
    """FastAPI dependency. boto3 clients are thread-safe, so one is shared."""
    settings = get_settings()
    client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
    )
    return ObjectStore(client, settings.s3_bucket)
