"""Revisions of the contract made from one accepted proposal.

The client accepted the PROPOSAL once. If the facts later change (the site address is corrected, the wording is updated) the
office generates the contract again. Every contract made is kept, with its own signing history. Exactly one is the CURRENT
one (ProposalAcceptance.contract_id points at it); the rest are marked as replaced. A revision is not a new acceptance and
does not ask the client to accept the proposal again; the client still signs the contract itself. Nothing here writes to
an acceptance record's facts, a signature request or a contract: it only reads, and decides what may be sent."""
from __future__ import annotations

from typing import List, Optional

from app.models.project_contract import GeneratedProjectContract

_FACT_LABELS = (("project_address", "the site address"), ("total", "the contract amount"), ("subtotal", "the amount before tax"),
                ("tax_percent", "the tax rate"), ("client_name", "the customer name"), ("project_name", "the project name"),
                ("estimate_number", "the estimate number"), ("estimate_version_number", "the estimate version"))


def revisions(contract_or_proposal_id, organization_id: str) -> List[GeneratedProjectContract]:
    proposal_id = getattr(contract_or_proposal_id, "proposal_id", contract_or_proposal_id)
    if not proposal_id:
        return []
    return (GeneratedProjectContract.query.filter_by(organization_id=organization_id, proposal_id=proposal_id)
            .order_by(GeneratedProjectContract.id).all())


def current_contract(proposal_id, organization_id: str) -> Optional[GeneratedProjectContract]:
    """The contract the acceptance points at; if it points at none, the newest one."""
    from app.models.proposal_acceptance import ProposalAcceptance

    rows = revisions(proposal_id, organization_id)
    if not rows:
        return None
    acceptance = ProposalAcceptance.query.filter_by(proposal_id=proposal_id, organization_id=organization_id).first()
    if acceptance is not None and acceptance.contract_id:
        for row in rows:
            if row.id == acceptance.contract_id:
                return row
    return rows[-1]


def _facts(contract) -> dict:
    snap = contract.snapshot
    return dict(snap.commercial_variables_json or {}) if snap is not None else {}


def what_changed(earlier, later) -> List[str]:
    a, b = _facts(earlier), _facts(later)
    out = [f"{label} ({a.get(key)} became {b.get(key)})" for key, label in _FACT_LABELS if a.get(key) != b.get(key)]
    if earlier.snapshot is not None and later.snapshot is not None and \
            earlier.snapshot.legal_content_sha256 != later.snapshot.legal_content_sha256:
        out.append("the contract wording")
    return out


def info(contract, organization_id: str) -> dict:
    """Plain facts about where this contract sits among the revisions of its proposal."""
    rows = revisions(contract, organization_id)
    current = current_contract(contract.proposal_id, organization_id) if rows else None
    position = next((i for i, r in enumerate(rows, 1) if r.id == contract.id), 1)
    earlier = rows[position - 2] if position > 1 else None
    return {
        "position": position, "total": len(rows), "is_current": current is not None and current.id == contract.id,
        "is_revision": position > 1, "current": current, "earlier": earlier,
        "changes": what_changed(earlier, contract) if earlier is not None else [],
        "replaced_by": None if current is None or current.id == contract.id else current,
    }


def _signing_state(contract_id: int, organization_id: str):
    from app.services.signing import overlay_for_contract

    return overlay_for_contract(contract_id, organization_id).request_status


def send_blocker(contract, organization_id: str, form) -> Optional[str]:
    """A plain sentence if this contract must not be sent for signature now, else None."""
    meta = info(contract, organization_id)
    if meta["replaced_by"] is not None:
        return (f"Contract {contract.contract_number} was replaced by {meta['replaced_by'].contract_number}. "
                f"Send {meta['replaced_by'].contract_number}; the older one is kept for the record.")
    for row in revisions(contract, organization_id):
        if row.id == contract.id:
            continue
        status = _signing_state(row.id, organization_id)
        if status == "EXECUTED":
            return (f"Contract {row.contract_number} for this proposal was already signed by the client. "
                    "A change after signing is an amendment, not a new copy of the contract. Ask the platform owner or counsel how to proceed.")
        if status in ("CREATED", "APPROVED_FOR_SIGNATURE", "SENT", "SIGNED"):
            return (f"Contract {row.contract_number} is already out for signature. Void that request first so the client "
                    f"cannot sign the old version, then send {contract.contract_number}.")
    if meta["is_revision"] and (form.get("reviewed_revision") or "").strip() != "yes":
        return ("This contract was revised after the proposal was accepted. Read the changes, tick that you reviewed it, then send. "
                "The client's acceptance of the proposal stands; they still sign this contract.")
    return None
