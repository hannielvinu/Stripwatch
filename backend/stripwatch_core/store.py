"""Storage: the failed-batch index (a versioned JSON object in S3) and family shelves (DynamoDB).

Why this split: lookups need every batch key in memory for sub-millisecond, look-alike-aware matching,
so the whole index (~1.5 MB) is one S3 object that each Lambda container caches by ETag. Shelves are
small, per-family, written rarely and read by key, which is exactly DynamoDB's sweet spot.

A FileStore with the same methods backs the local dev server and the tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from typing import Any

from .match import Index
from .normalize import confusable_key, norm_batch

SHELF_ITEM_LIMIT = 40


def new_secret() -> str:
    return secrets.token_urlsafe(16)


def hash_secret(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _item_key(item: dict) -> str:
    return hashlib.sha1((norm_batch(item.get("batch")) + "|" + (item.get("product") or "").lower()).encode()).hexdigest()[:12]


class BaseStore:
    # ---- index
    def load_index_records(self) -> tuple[list[dict], dict]:
        raise NotImplementedError

    def save_index_records(self, records: list[dict], meta: dict) -> None:
        raise NotImplementedError

    _cache: dict[str, Any] = {}

    def index(self) -> tuple[Index, dict]:
        tag = self.index_version()
        c = self._cache
        if c.get("tag") != tag or "index" not in c:
            recs, meta = self.load_index_records()
            c.update(tag=tag, index=Index(recs), meta=meta, records=recs)
        return c["index"], c["meta"]

    def index_version(self) -> str:
        raise NotImplementedError

    # ---- shelves
    def put(self, pk: str, sk: str, attrs: dict) -> None:
        raise NotImplementedError

    def get(self, pk: str, sk: str) -> dict | None:
        raise NotImplementedError

    def query(self, pk: str, prefix: str = "") -> list[dict]:
        raise NotImplementedError

    def delete(self, pk: str, sk: str) -> None:
        raise NotImplementedError

    def create_shelf(self, lang: str, email: str | None) -> tuple[str, str]:
        shelf_id, secret = secrets.token_hex(6), new_secret()
        self.put(f"S#{shelf_id}", "META", {"secret_hash": hash_secret(secret), "link_key": secret, "lang": lang, "email": email or "",
                                            "email_verified": False, "created": int(time.time())})
        return shelf_id, secret

    def shelf_meta(self, shelf_id: str, secret: str) -> dict | None:
        m = self.get(f"S#{shelf_id}", "META")
        if not m or not secrets.compare_digest(m.get("secret_hash", ""), hash_secret(secret or "")):
            return None
        return m

    def add_item(self, shelf_id: str, item: dict) -> dict:
        items = self.query(f"S#{shelf_id}", "I#")
        if len(items) >= SHELF_ITEM_LIMIT:
            raise ValueError("shelf is full")
        key = _item_key(item)
        bk = norm_batch(item.get("batch"))
        clean = {"product": (item.get("product") or "")[:120], "batch": (item.get("batch") or "")[:40],
                 "batch_key": bk, "exp": (item.get("exp") or "")[:20], "added": int(time.time())}
        self.put(f"S#{shelf_id}", f"I#{key}", clean)
        # reverse entries so a new list can find this shelf by batch key or look-alike key
        self.put(f"W#{bk}", f"S#{shelf_id}#I#{key}", {"shelf": shelf_id, "item": key})
        self.put(f"WC#{confusable_key(bk)}", f"S#{shelf_id}#I#{key}", {"shelf": shelf_id, "item": key})
        return {"id": key, **clean}

    def remove_item(self, shelf_id: str, key: str) -> None:
        it = self.get(f"S#{shelf_id}", f"I#{key}")
        if it:
            self.delete(f"W#{it['batch_key']}", f"S#{shelf_id}#I#{key}")
            self.delete(f"WC#{confusable_key(it['batch_key'])}", f"S#{shelf_id}#I#{key}")
        self.delete(f"S#{shelf_id}", f"I#{key}")

    def items(self, shelf_id: str) -> list[dict]:
        return [{"id": i["sk"][2:], **{k: v for k, v in i.items() if k not in ("pk", "sk")}} for i in self.query(f"S#{shelf_id}", "I#")]

    def watchers(self, batch_key: str) -> list[dict]:
        seen, out = set(), []
        for row in self.query(f"W#{batch_key}") + self.query(f"WC#{confusable_key(batch_key)}"):
            k = (row["shelf"], row["item"])
            if k not in seen:
                seen.add(k)
                out.append(row)
        return out


class FileStore(BaseStore):
    """JSON-file store for local development and tests (same behaviour as DynamoStore)."""

    def __init__(self, root: str, index_path: str):
        self.root, self.index_path = root, index_path
        os.makedirs(root, exist_ok=True)
        self.db_path = os.path.join(root, "db.json")
        self._cache = {}

    def _db(self) -> dict:
        try:
            return json.load(open(self.db_path))
        except FileNotFoundError:
            return {}

    def _save(self, db: dict) -> None:
        tmp = self.db_path + ".tmp"
        json.dump(db, open(tmp, "w"))
        os.replace(tmp, self.db_path)

    def index_version(self) -> str:
        st = os.stat(self.index_path)
        return f"{st.st_mtime_ns}-{st.st_size}"

    def load_index_records(self):
        recs = json.load(open(self.index_path))
        meta_path = self.index_path.replace(".json", ".meta.json")
        meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
        return recs, meta

    def save_index_records(self, records, meta):
        json.dump(records, open(self.index_path, "w"), ensure_ascii=False, separators=(",", ":"))
        json.dump(meta, open(self.index_path.replace(".json", ".meta.json"), "w"), indent=1)

    def put(self, pk, sk, attrs):
        db = self._db()
        db[f"{pk}\x00{sk}"] = {"pk": pk, "sk": sk, **attrs}
        self._save(db)

    def get(self, pk, sk):
        return self._db().get(f"{pk}\x00{sk}")

    def query(self, pk, prefix=""):
        return sorted([v for v in self._db().values() if v["pk"] == pk and v["sk"].startswith(prefix)], key=lambda v: v["sk"])

    def delete(self, pk, sk):
        db = self._db()
        db.pop(f"{pk}\x00{sk}", None)
        self._save(db)


class AwsStore(BaseStore):
    """S3 for the index, DynamoDB (single table, pk/sk) for shelves, watches, alerts and run logs."""

    def __init__(self, table: str, bucket: str, index_key: str = "index/index.json"):
        import boto3

        self.s3 = boto3.client("s3")
        self.table = boto3.resource("dynamodb").Table(table)
        self.bucket, self.index_key = bucket, index_key
        self._cache = {}
        self._tag_checked = 0.0
        self._tag = ""

    def index_version(self) -> str:
        # HEAD at most once a minute per container
        if time.time() - self._tag_checked > 60 or not self._tag:
            self._tag = self.s3.head_object(Bucket=self.bucket, Key=self.index_key)["ETag"]
            self._tag_checked = time.time()
        return self._tag

    def load_index_records(self):
        body = self.s3.get_object(Bucket=self.bucket, Key=self.index_key)["Body"].read()
        recs = json.loads(body)
        try:
            meta = json.loads(self.s3.get_object(Bucket=self.bucket, Key="index/meta.json")["Body"].read())
        except self.s3.exceptions.NoSuchKey:
            meta = {}
        return recs, meta

    def save_index_records(self, records, meta):
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        body = json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode()
        self.s3.put_object(Bucket=self.bucket, Key=f"index/history/index-{stamp}.json", Body=body, ContentType="application/json")
        self.s3.put_object(Bucket=self.bucket, Key=self.index_key, Body=body, ContentType="application/json")
        self.s3.put_object(Bucket=self.bucket, Key="index/meta.json", Body=json.dumps(meta).encode(), ContentType="application/json")
        self._tag = ""

    def put(self, pk, sk, attrs):
        self.table.put_item(Item={"pk": pk, "sk": sk, **attrs})

    def get(self, pk, sk):
        return self.table.get_item(Key={"pk": pk, "sk": sk}).get("Item")

    def query(self, pk, prefix=""):
        from boto3.dynamodb.conditions import Key

        cond = Key("pk").eq(pk) & Key("sk").begins_with(prefix) if prefix else Key("pk").eq(pk)
        out, kw = [], {"KeyConditionExpression": cond}
        while True:
            r = self.table.query(**kw)
            out += r["Items"]
            if "LastEvaluatedKey" not in r:
                return out
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def delete(self, pk, sk):
        self.table.delete_item(Key={"pk": pk, "sk": sk})


def from_env() -> BaseStore:
    if os.environ.get("TABLE_NAME"):
        return AwsStore(os.environ["TABLE_NAME"], os.environ["DATA_BUCKET"])
    root = os.environ.get("STRIPWATCH_LOCAL_DIR", os.path.join(os.getcwd(), ".local"))
    return FileStore(root, os.environ.get("STRIPWATCH_INDEX", os.path.join(root, "index.json")))
