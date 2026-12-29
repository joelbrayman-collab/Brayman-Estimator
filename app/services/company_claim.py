"""One durable claim per company for every action that moves money or numbers (service invoices, project invoices, payments,
reversals, void). The claim is a no-op UPDATE on the company's own row, taken BEFORE anything is read: on SQLite it takes the database
write lock, on PostgreSQL it holds a non-key row lock (it does not block foreign-key inserts) until the commit or rollback that ends
the action. A second session waits here and then re-reads what the first one saved, so a check made on a stale reading can never be
acted on. Service and project money share the one claim, so they cannot interleave either. Any refusal or failure rolls back, which
releases it. It is not a second ledger: it stores nothing."""
from __future__ import annotations

import functools

from sqlalchemy import text as sa_text

from app import db


def claim_company(org) -> None:
    db.session.execute(sa_text("UPDATE organizations SET legal_name = legal_name WHERE id = :o"), {"o": org})
    db.session.expire_all()


def serialised(fn):
    """Run a money action (first argument: the company id) under the company claim; roll back on any exception."""
    @functools.wraps(fn)
    def run(org, *args, **kwargs):
        claim_company(org)
        try:
            return fn(org, *args, **kwargs)
        except BaseException:
            db.session.rollback()
            raise
    return run
