"""Who a customer document goes to (V2-016): a saved contact of the project's customer, picked by the office.

Only an active contact of THIS customer in THIS company with an email address can be chosen; anything else is refused
with the same plain answer. A document already issued keeps the recipient it was issued to: nothing here rewrites one."""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from app import db
from app.models import Client
from app.models.company_admin import ClientContact

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RecipientError(ValueError):
    pass


def contact_options(organization_id: str, client_id: Optional[int]) -> List[dict]:
    """The customer's active contacts that have an email, main contact first (empty when none)."""
    if not client_id:
        return []
    client = db.session.get(Client, client_id)
    if client is None or client.organization_id != organization_id:
        return []
    rows = (ClientContact.query.filter_by(organization_id=organization_id, client_id=client_id, is_active=True)
            .order_by(ClientContact.is_primary.desc(), ClientContact.id.asc()).all())
    return [{"id": c.id, "name": c.name, "role": c.role_title or "", "email": c.email, "main": c.is_primary}
            for c in rows if c.email and _EMAIL.match(c.email)]


def resolve_contact(organization_id: str, client_id: Optional[int], contact_id) -> Optional[Tuple[str, str]]:
    """(name, email) of the chosen contact; None when nothing was chosen. RecipientError for any contact that is not
    this customer's active contact with an email."""
    raw = str(contact_id or "").strip()
    if not raw:
        return None
    try:
        cid = int(raw)
    except ValueError:
        raise RecipientError("Choose one of this customer's contacts.")
    row = ClientContact.query.filter_by(id=cid, client_id=client_id, organization_id=organization_id, is_active=True).first() if client_id else None
    if row is None or not row.email or not _EMAIL.match(row.email):
        raise RecipientError("That contact is not available for this customer, or has no email address. Choose another or type the details.")
    return row.name, row.email
