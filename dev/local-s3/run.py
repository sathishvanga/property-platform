"""The local stand-in for S3: moto, whose files survive a restart.

Moto keeps everything in memory, so stopping Docker lost every photo and document while the
database still named them. This starts moto, puts back the files saved in the volume, and then
copies every change to the volume. Development only: AWS uses real S3.
"""

import hashlib
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import boto3
from botocore.config import Config

STATE = Path("/state")
READY = Path("/tmp/restored")
URL = "http://127.0.0.1:5050"
EVERY_SECONDS = 2
s3 = boto3.client(
    "s3", endpoint_url=URL, region_name="eu-west-2", aws_access_key_id="local",
    aws_secret_access_key="local", config=Config(s3={"addressing_style": "path"}),
)  # fmt: skip


def buckets() -> list[str]:
    return [b["Name"] for b in s3.list_buckets()["Buckets"]]


def listing(bucket: str) -> dict[str, str]:
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket)
    return {o["Key"]: o["ETag"] for page in pages for o in page.get("Contents", [])}


def wait_until_up() -> None:
    for _ in range(120):
        try:
            buckets()
            return
        except Exception:
            time.sleep(0.25)
    sys.exit("moto did not start")


def paths(bucket: str, key: str) -> tuple[Path, Path]:
    name = hashlib.sha256(key.encode()).hexdigest()
    return STATE / bucket / f"{name}.bin", STATE / bucket / f"{name}.json"


def restore() -> dict[str, dict[str, str]]:
    known: dict[str, dict[str, str]] = {}
    for folder in sorted(p for p in STATE.iterdir() if p.is_dir()):
        s3.create_bucket(
            Bucket=folder.name, CreateBucketConfiguration={"LocationConstraint": "eu-west-2"}
        )
        for note in folder.glob("*.json"):
            meta = json.loads(note.read_text())
            s3.put_object(
                Bucket=folder.name,
                Key=meta["key"],
                Body=note.with_suffix(".bin").read_bytes(),
                **meta["headers"],
            )
        known[folder.name] = listing(folder.name)
    return known


def save(known: dict[str, dict[str, str]]) -> None:
    for bucket in buckets():
        (STATE / bucket).mkdir(exist_ok=True)
        before, now = known.get(bucket, {}), listing(bucket)
        for key in now.keys() - before.keys() | {k for k in now if before.get(k) != now[k]}:
            obj = s3.get_object(Bucket=bucket, Key=key)
            headers = {h: obj[h] for h in ("ContentType", "CacheControl") if obj.get(h)}
            data, note = paths(bucket, key)
            data.write_bytes(obj["Body"].read())
            # The note is written last and in one step: a file without one is not restored.
            part = note.with_suffix(".part")
            part.write_text(json.dumps({"key": key, "headers": headers}))
            part.replace(note)
        for key in before.keys() - now.keys():
            for path in reversed(paths(bucket, key)):
                path.unlink(missing_ok=True)
        known[bucket] = now


def main() -> None:
    READY.unlink(missing_ok=True)
    stopping: list[int] = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda n, _frame: stopping.append(n))
    moto = subprocess.Popen(["moto_server", "-H", "0.0.0.0", "-p", "5050"], start_new_session=True)
    wait_until_up()
    known = restore()
    READY.touch()
    print(f"local S3 ready, {sum(map(len, known.values()))} files put back", flush=True)
    while not stopping and moto.poll() is None:
        try:
            save(known)
        except Exception as exc:  # a file deleted while it was being read: next round has it
            print(f"not saved yet: {exc}", flush=True)
        time.sleep(EVERY_SECONDS)
    if moto.poll() is None:
        save(known)
        moto.terminate()
    sys.exit(moto.wait() if not stopping else 0)


main()
