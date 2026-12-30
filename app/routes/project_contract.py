"""Project contract review. Uses the existing generation service.

Does not send a signing link. Does not live in the project hub assembler.
"""

from io import BytesIO

from flask import current_app, flash, redirect, render_template, request, send_file, session, url_for

from app import db
from app.models.estimate import Estimate, EstimateVersion
from app.models.project import Project
from app.models.project_contract import GeneratedProjectContract
from app.models.proposal import Proposal
from app.presentation import contractor_copy
from app.routes.projects import projects_bp
from app.services.auth import current_actor_display_name
from app.services.contract_artifact_storage import ContractArtifactStorageError
from app.services.contract_generation import (
    ELIGIBLE_PROPOSAL_STATUSES,
    ELIGIBLE_VERSION_STATUSES,
    generate_project_contract,
    retrieve_generated_contract_docx,
)
from app.services.brayman_v1_contract_presentation import (
    BRAYMAN_V1_PRESENTATION_MEDIA_TYPE,
    brayman_v1_presentation_master,
)
from app.services.legal_content import select_legal_content_package_for_project
from app.services.organizations import get_current_organization_id

_BLOCK_SENTENCES = {
    "MISSING_COMMERCIAL_FACTS": (
        "The project needs a customer, a project name, a street address, "
        "an estimate number, and a contract amount before a contract can be generated."
    ),
    "JURISDICTION_UNRESOLVED": contractor_copy.CONTRACT_LOCATION_INCOMPLETE,
    "NO_ACTIVE_PACKAGE": contractor_copy.CONTRACT_NO_ACTIVE_PACKAGE,
    "PACKAGE_NOT_ACTIVE": contractor_copy.CONTRACT_NO_ACTIVE_PACKAGE,
    "PACKAGE_NOT_EFFECTIVE": contractor_copy.CONTRACT_PACKAGE_NOT_USABLE,
    "PACKAGE_SUPERSEDED_NO_ACTIVE_REPLACEMENT": contractor_copy.CONTRACT_NO_ACTIVE_PACKAGE,
    "DRAFT_ESTIMATE_VERSION": (
        "The estimate is still a draft. Issue and lock it before generating a contract."
    ),
    "ESTIMATE_VERSION_NOT_LOCKED": (
        "The estimate is not locked. Lock the issued estimate before generating a contract."
    ),
    "ESTIMATE_VERSION_NOT_ELIGIBLE": (
        "The estimate must be issued or accepted before a contract can be generated."
    ),
    "PROPOSAL_NOT_ELIGIBLE": (
        "The proposal must be issued or accepted before a contract can be generated."
    ),
    "PROPOSAL_REQUIRED": (
        "Choose the proposal this contract is for. A contract is not generated "
        "without that proposal."
    ),
}


def _eligible_pairs(project_id: int):
    pairs = []
    estimates = Estimate.query.filter_by(project_id=project_id).all()
    for estimate in estimates:
        for version in estimate.versions:
            if version.status not in ELIGIBLE_VERSION_STATUSES or not version.is_locked:
                continue
            proposals = Proposal.query.filter_by(estimate_version_id=version.id).all()
            for proposal in proposals:
                if proposal.status not in ELIGIBLE_PROPOSAL_STATUSES:
                    continue
                pairs.append(
                    {
                        "estimate_version_id": version.id,
                        "proposal_id": proposal.id,
                        "estimate_number": estimate.estimate_number,
                        "proposal_number": proposal.proposal_number,
                        "proposal_status": proposal.status,
                        "total": version.total,
                    }
                )
    return pairs


def _contracts(project_id: int, organization_id: str):
    return (
        GeneratedProjectContract.query.filter_by(
            project_id=project_id,
            organization_id=organization_id,
        )
        .order_by(GeneratedProjectContract.generated_at.desc(), GeneratedProjectContract.id.desc())
        .all()
    )


@projects_bp.route("/<int:id>/contract", methods=["GET"])
def review_contract(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    selection = select_legal_content_package_for_project(project.id)
    contract_copy = contractor_copy.contract_selection_copy(selection)
    from app.services.signing import overlay_for_contract

    contracts = _contracts(project.id, org_id)
    overlays = {row.id: overlay_for_contract(row.id, org_id) for row in contracts}
    from app.services.proposal_acceptance import acceptance_for_contract

    acceptances = {row.id: acceptance_for_contract(row.id, org_id) for row in contracts}
    from app.services.contract_revision import info as revision_info

    revisions = {row.id: revision_info(row, org_id) for row in contracts}
    invitation_request_id = session.get("signing_invitation_request_id")
    gaps = _page_gaps(project, org_id)
    return render_template(
        "projects/contract_review.html",
        project=project,
        contract_copy=contract_copy,
        pairs=_eligible_pairs(project.id),
        contracts=contracts,
        signing_overlays=overlays,
        contract_revisions=revisions,
        contract_acceptances={key: value for key, value in acceptances.items() if value is not None},
        invitation_request_id=invitation_request_id,
        invitation_url=session.get("signing_invitation_url") or "",
        generated_note=contractor_copy.CONTRACT_GENERATED_NOT_SIGNED,
        contract_gaps=gaps,
    )


def _page_gaps(project, org_id):
    """What stands in the way of a contract for this job's newest estimate and proposal, in plain words with the fix."""
    from flask_login import current_user

    from app.services.contract_readiness import contract_gaps

    proposal = (Proposal.query.join(Estimate, Estimate.id == Proposal.estimate_id)
                .filter(Estimate.project_id == project.id, Proposal.status.in_(tuple(ELIGIBLE_PROPOSAL_STATUSES)))
                .order_by(Proposal.id.desc()).first())
    if proposal is None or proposal.estimate_version is None:
        return []
    try:
        return contract_gaps(project, proposal.estimate_version, proposal, organization_id=org_id, user=current_user)
    except Exception:  # noqa: BLE001 - guidance never breaks the page
        return []


@projects_bp.route("/<int:id>/contract/generate", methods=["POST"])
def generate_contract(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    version_id = request.form.get("estimate_version_id", type=int)
    proposal_id = request.form.get("proposal_id", type=int)
    actor = current_actor_display_name(fallback="Brayman Construction")
    result = generate_project_contract(
        project.id,
        version_id or 0,
        organization_id=org_id,
        presentation_master=brayman_v1_presentation_master(),
        actor_identifier=actor,
        actor_kind="HUMAN",
        proposal_id=proposal_id,
        commit=False,  # the contract, its snapshot and the acceptance's pointer are saved together, or not at all
    )
    if not result.generated:
        db.session.rollback()
        sentence = _BLOCK_SENTENCES.get(
            result.block_code or "",
            "The contract was not generated.",
        )
        from flask_login import current_user

        from app.services.contract_readiness import contract_gaps

        version = db.session.get(EstimateVersion, version_id) if version_id else None
        proposal = db.session.get(Proposal, proposal_id) if proposal_id else None
        gaps = []
        if version is not None and version.estimate is not None and version.estimate.project_id == project.id:
            gaps = contract_gaps(project, version, proposal, organization_id=org_id, user=current_user,
                                 block_code=result.block_code if result.block_code != "MISSING_COMMERCIAL_FACTS" else None)
        if gaps:
            flash("The contract could not be made yet. Missing: " + " ".join(g["text"] for g in gaps), "error")
        else:
            flash(f"{sentence} Office detail: {result.block_code}.", "error")
    else:
        try:
            _link_acceptance(proposal_id, org_id, result)
            db.session.commit()
        except Exception:
            # Fail closed: nothing was saved (no half-made revision), so the proposal still points at the contract it did.
            db.session.rollback()
            current_app.logger.exception("contract for proposal %s not saved; link and contract rolled back together", proposal_id)
            flash("The contract could not be saved, so nothing was changed. Press Generate contract again.", "error")
            return redirect(url_for("projects.review_contract", id=project.id))
        if getattr(result, "already_made", False):
            flash("This contract was already made from the same wording and facts, so no second copy was created.", "success")
        else:
            flash(contractor_copy.CONTRACT_GENERATED_NOT_SIGNED, "success")
    return redirect(url_for("projects.review_contract", id=project.id))


def _link_acceptance(proposal_id, org_id, result) -> None:
    """Point the client's acceptance at the contract just made (or, when the same facts come back, at the earlier one:
    an intentional revert). Flushes only: the caller commits this together with the contract, so there is no state where
    both contracts exist and the proposal still points at the old one. Raises on failure; the caller rolls everything back."""
    from app.models.proposal_acceptance import ProposalAcceptance

    if not proposal_id or not getattr(result, "contract_id", None):
        return
    acceptance = ProposalAcceptance.query.filter_by(proposal_id=proposal_id, organization_id=org_id).first()
    if acceptance is not None and acceptance.contract_id != result.contract_id:
        acceptance.contract_id = result.contract_id
        acceptance.contract_block_code = None
        db.session.flush()


@projects_bp.route("/<int:id>/contract/<int:contract_id>/download", methods=["GET"])
def download_generated_contract(id, contract_id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    contract = GeneratedProjectContract.query.filter_by(
        id=contract_id,
        project_id=project.id,
        organization_id=org_id,
    ).first_or_404()
    snapshot = contract.snapshot
    if snapshot is None:
        flash(
            "The saved contract is missing. Ask your administrator to restore it before sending.",
            "error",
        )
        return redirect(url_for("projects.review_contract", id=project.id))
    try:
        data = retrieve_generated_contract_docx(snapshot)
    except (ContractArtifactStorageError, ValueError):
        # Missing on disk, or the bytes no longer match the frozen SHA-256: never served.
        current_app.logger.error(
            "Generated contract %s file is missing or failed its SHA-256 check", contract.id
        )
        flash(
            "The stored contract file could not be opened. Nothing was downloaded. "
            "Ask your administrator to check the saved copy before sending.",
            "error",
        )
        return redirect(url_for("projects.review_contract", id=project.id))
    if not data:
        flash("The contract file is unavailable. Ask your administrator to check the saved copy before sending.", "error")
        return redirect(url_for("projects.review_contract", id=project.id))
    media_type = contract.artifact_media_type or ""
    pdf = media_type == BRAYMAN_V1_PRESENTATION_MEDIA_TYPE
    response = send_file(
        BytesIO(data),
        mimetype=media_type
        or "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        as_attachment=not pdf,
        download_name=(
            f"{contract.contract_number}.pdf"
            if pdf
            else f"{contract.contract_number}.docx"
        ),
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response
