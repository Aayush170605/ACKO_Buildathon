"""Idempotency keys (CP-18): a change sent twice is done once.

A page sends `Idempotency-Key: <uuid>` with a change and reuses that key when it sends the same change
again (a double click, a retry after a lost answer). The first request does the work and saves its answer
in the same transaction; a repeat gets that answer back without doing anything. Two identical requests at
the same moment take turns on a lock, so they too give one change and the same answer.

- The same key with another body, or on another endpoint, is a mistake: 422.
- Only successful answers are saved. A request that failed can be sent again with the same key.
- Keys are per caller (a username or a customer id) and last 24 hours; the worker deletes old ones.
- Without the header nothing changes (the checkers never send it).
"""

import hashlib
import json
from datetime import timedelta

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models
from .auth import Principal

HEADER = "Idempotency-Key"
LIFETIME = timedelta(hours=24)
MAX_KEY = 200


def _subject(user: Principal) -> str:
    return user.username or user.customer_id or "anonymous"


def _hash(body: BaseModel | dict | None) -> str:
    data = body.model_dump(mode="json") if isinstance(body, BaseModel) else body
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


class Idempotency:
    """Used by an endpoint: `seen = idem.replay(s)` first, `idem.remember(s, answer)` before its commit."""

    def __init__(self, request: Request, user: Principal, body: BaseModel | dict | None):
        self.key = (request.headers.get(HEADER) or "").strip()
        self.subject, self.method, self.path = _subject(user), request.method, request.url.path
        self.body = body
        if len(self.key) > MAX_KEY or not self.key.isprintable():
            raise HTTPException(400, f"{HEADER} must be printable and at most {MAX_KEY} characters.")

    def replay(self, s: Session) -> JSONResponse | None:
        """The saved answer when this request was done before, else None (and the caller does the work).
        Holds a lock until the caller's transaction ends, so a twin request waits and then gets the answer."""
        if not self.key:
            return None
        s.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"{self.subject}|{self.key}"))))
        row = s.get(models.IdempotencyKey, (self.key, self.subject))
        if row and s.scalar(select(row.created_at < func.now() - LIFETIME)):
            s.delete(row)  # expired: this is a new request
            s.flush()
            row = None
        if row is None:
            return None
        if (row.method, row.path) != (self.method, self.path):
            raise HTTPException(422, f"This {HEADER} was already used for {row.method} {row.path}. Use a new key for a new request.")
        if row.request_hash != _hash(self.body):
            raise HTTPException(422, f"This {HEADER} was already used with different details. Use a new key for a new request.")
        return JSONResponse(row.response_body, status_code=row.status_code, headers={"Idempotent-Replayed": "true"})

    def remember(self, s: Session, answer: dict, status_code: int = 200) -> None:
        """Save the answer in the caller's transaction, before it commits."""
        if self.key:
            s.add(
                models.IdempotencyKey(
                    key=self.key,
                    subject=self.subject,
                    method=self.method,
                    path=self.path,
                    request_hash=_hash(self.body),
                    status_code=status_code,
                    response_body=json.loads(json.dumps(answer, default=str)),
                )
            )
