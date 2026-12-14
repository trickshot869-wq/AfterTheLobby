"""Upload rendered media to Cloudinary or Cloudflare R2 to get a stable public HTTPS URL for Buffer."""

from __future__ import annotations

import os
from pathlib import Path

import requests


def upload_media(file_path: Path, resource_type: str = "video") -> str:
    host = os.getenv("MEDIA_HOST", "cloudinary").strip().lower()
    if host == "r2":
        return _upload_r2(file_path)
    return _upload_cloudinary(file_path, resource_type=resource_type)


def _upload_cloudinary(file_path: Path, resource_type: str = "video") -> str:
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    upload_preset = os.getenv("CLOUDINARY_UPLOAD_PRESET", "").strip()
    if not cloud_name or not upload_preset:
        raise ValueError("Set CLOUDINARY_CLOUD_NAME and CLOUDINARY_UPLOAD_PRESET for Cloudinary hosting.")

    endpoint = f"https://api.cloudinary.com/v1_1/{cloud_name}/{resource_type}/upload"
    with file_path.open("rb") as fh:
        resp = requests.post(
            endpoint,
            data={"upload_preset": upload_preset},
            files={"file": fh},
            timeout=120,
        )
    if not resp.ok:
        raise RuntimeError(f"Cloudinary {resp.status_code}: {resp.text}")
    return resp.json()["secure_url"]


def _upload_r2(file_path: Path) -> str:
    endpoint = os.getenv("R2_ENDPOINT_URL", "").strip()
    access_key = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    secret_key = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("R2_BUCKET_NAME", "").strip()
    public_base = os.getenv("R2_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not all([endpoint, access_key, secret_key, bucket, public_base]):
        raise ValueError("Missing one or more R2_* environment variables.")

    import boto3

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )
    key = f"after-the-lobby/{file_path.name}"
    s3.upload_file(str(file_path), bucket, key)
    return f"{public_base}/{key}"
