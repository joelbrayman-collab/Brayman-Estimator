"""Pilot read-only answers (V2-098 FC-029): answer(question) -> {"text": str, "links": [{"label", "url"}]}.

Deterministic and local: keyword rules over the signed-in person's own company records, no model, no network, no writes.
What may be read follows the existing rules and fails closed:

* the person must be signed in, active, a contractor member (never a supplier login) with exactly ONE active membership; that
  membership's company is the only company read. A revoked, inactive, ambiguous or switched-away membership gives no records;
* a Field-only member (the existing FIELD_ONLY restriction) reaches only their own assigned service calls and the Field how-to
  lessons: no quotes, invoices, projects or other people's calls;
* every query is filtered by that company id, so a same-named customer, call number or project in another company never appears;
* wages, rates, costs, margins, profit, payroll and anything like them are refused by name and never read; the only money shown is
  an invoice's own total, paid and balance, which the Office invoice page shows to every Office member;
* nothing here adds, changes or sends anything.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from flask import url_for
from flask_login import current_user

MAX_ROWS = 5

_SENSITIVE = re.compile(
    r"\b(wage|wages|salary|salaries|payroll|pay rate|hourly rate|labou?r rate|rates?|cost|costs|costing|margin|margins|profit|"
    r"profitable|markup|mark-up|loaded|overhead|sin|banking|bank account|password|passwords)\b", re.I)
_STOP = frozenset("""a an and are as at be by can do does for from how i in is it me my of on or our show so tell that the this to
us was we what when where which who why will with you your please need want find get give list open lookup look up about any all
there their them they if""".split())
_HOWTO = re.compile(r"\b(how (do|can|should|would|to)|how-to|where (do|can)|what('s| is) the (way|steps?)|steps? to|help me (with|to)|"
                    r"teach|guide|instructions?|tutorial|training)\b", re.I)
_NUMBER = re.compile(r"\b([A-Za-z]{1,6}-(?:\d{2,4}-)?\d{1,6})\b")

_NO_ACCESS = "I can't look anything up for this sign-in. Sign in with your company login and try again."
_FIELD_ONLY_TEXT = "That is office information, so it is not available on a Field login. I can show your own calls for today and how-to help for Field."
_SENSITIVE_TEXT = ("I can't answer questions about wages, rates, costs, margins, profit or other private figures here. "
                   "Ask the office, or use the screens that are made for them.")
_HELP = ("I can look up service calls, quick quotes, invoices and projects by number or customer name, and answer how-to "
         "questions about using CalibraytAI. For example: \"open service calls\", \"quote QQ-0001\", \"unpaid invoices\", "
         "\"project Marsh\", \"how do I send my hours\".")


def _link(label: str, endpoint: str, **values) -> Optional[Dict[str, str]]:
    try:
        return {"label": label, "url": url_for(endpoint, **values)}
    except Exception:  # an endpoint that is not on this site simply gets no link
        return None


def _links(*items) -> List[Dict[str, str]]:
    return [i for i in items if i]


def _out(text: str, links=None) -> dict:
    return {"text": str(text), "links": list(links or [])}


def _scope():
    """(user, organization id, field_only) for the signed-in person, or None when anything is not clean."""
    from app.services.access_domains import user_is_field_only
    from app.services.organizations import resolve_membership_organization_id
    from app.services.supplier_hub import principal_class

    user = current_user
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return None
    try:
        org = resolve_membership_organization_id(user)       # exactly one active membership, else refused
    except Exception:
        return None
    if principal_class(user) != "CONTRACTOR":
        return None
    return user, org, bool(user_is_field_only(user, org))


def _words(question: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9']+", question.lower()) if w not in _STOP and len(w) > 1]


def _name_fragment(question: str) -> str:
    """A customer or project name typed after for / at / of / called / named / about, or in quotes."""
    quoted = re.search(r"[\"“']([^\"”']{2,60})[\"”']", question)
    if quoted:
        return quoted.group(1).strip()
    match = re.search(r"\b(?:for|at|of|called|named|about|from)\s+(?:the\s+)?([A-Za-z0-9][A-Za-z0-9 .&'-]{1,59})", question)
    if match:
        text = re.sub(r"\b(please|thanks|thank you)\b.*$", "", match.group(1), flags=re.I)
        return text.strip(" ?.!'-")
    return ""


def answer(question: str) -> dict:
    """Never raises: any failure is a plain refusal with no links."""
    try:
        text = " ".join(str(question or "").split())[:300]
        if not text:
            return _out(_HELP)
        if _SENSITIVE.search(text):
            return _out(_SENSITIVE_TEXT)
        scope = _scope()
        if scope is None:
            return _out(_NO_ACCESS)
        user, org, field_only = scope
        lower = text.lower()
        number = _NUMBER.search(text)
        wants = {
            "invoice": bool(re.search(r"\b(invoices?|owing|owe|owed|unpaid|balance|outstanding|paid|receivable)\b", lower)),
            "quote": bool(re.search(r"\b(quotes?|quotation|quick quote|estimate)\b", lower)),
            "call": bool(re.search(r"\b(service calls?|calls?|work orders?|dispatch|schedule[ds]?|today|assigned|my work|my jobs?)\b", lower)),
            "project": bool(re.search(r"\b(projects?|jobs?|sites?)\b", lower)),
        }
        # An explicit number picks its own kind.
        if number:
            prefix = number.group(1).split("-")[0].upper()
            kind = {"QQ": "quote", "INV": "invoice", "SJI": "invoice", "SWO": "call", "SC": "call", "WO": "call"}.get(prefix)
            if kind:
                wants = {k: k == kind for k in wants}
        if _HOWTO.search(text) and not number:
            return _howto(text, field_only)
        if field_only:
            if wants["call"] and not (wants["invoice"] or wants["quote"] or wants["project"]) or (number and wants["call"]):
                return _field_calls(org, user)
            if any(wants.values()):
                return _out(_FIELD_ONLY_TEXT)
            return _howto(text, field_only) if _words(text) else _out(_HELP)
        if wants["invoice"]:
            return _invoices(org, text, number.group(1) if number else None)
        if wants["quote"]:
            return _quotes(org, text, number.group(1) if number else None)
        if wants["call"]:
            return _calls(org, text, number.group(1) if number else None)
        if wants["project"] or number:
            return _projects(org, text, number.group(1) if number else None)
        return _howto(text, field_only)
    except Exception:
        return _out(_NO_ACCESS)


# ------------------------------------------------------------------------------------------------ service calls
def _call_line(order) -> str:
    when = ""
    if order.scheduled_start is not None:
        from app.services.local_time import format_local
        when = f", {format_local(order.scheduled_start, zone_label=False)}"
    who = f", {order.assigned_name}" if order.assigned_name else ", not assigned"
    return f"{order.number} {order.summary} ({order.status_label}{who}{when})"


def _listing(noun: str, rows, total: int, line, link_for, empty: str) -> dict:
    if not rows:
        return _out(empty)
    more = f" (showing {len(rows)})" if total > len(rows) else ""
    text = f"{total} {noun}{'' if total == 1 else 's'}{more if more else ''}:\n" + "\n".join("- " + line(r) for r in rows)
    return _out(text, _links(*(link_for(r) for r in rows)))


def _calls(org: str, text: str, number: Optional[str]) -> dict:
    from app.models import Client
    from app.models.service_work_order import ServiceWorkOrder as S

    q = S.query.filter(S.organization_id == org)
    lower = text.lower()
    if number:
        q = q.filter(db_upper(S.number) == number.upper())
    else:
        if re.search(r"\b(today|tomorrow)\b", lower):
            from datetime import timedelta
            from app.services.local_time import local_input_to_utc, local_today
            day = local_today() + timedelta(days=int("tomorrow" in lower))
            q = q.filter(S.scheduled_start >= local_input_to_utc(day.isoformat()),
                         S.scheduled_start < local_input_to_utc((day + timedelta(days=1)).isoformat()))
        if re.search(r"\bmy\b", lower):
            q = q.filter(S.assigned_user_id == current_user.id)
        statuses = [k for k, words in (("OPEN", ("unassigned", "new", "not assigned")), ("SCHEDULED", ("scheduled", "booked")),
                                       ("IN_PROGRESS", ("progress", "started", "working")),
                                       ("AWAITING_APPROVAL", ("approval", "waiting")), ("COMPLETED", ("completed", "done", "finished")),
                                       ("CANCELLED", ("cancelled", "canceled"))) if any(w in lower for w in words)]
        if statuses:
            q = q.filter(S.status.in_(statuses))
        elif "all" not in lower.split():
            q = q.filter(S.status.notin_(("COMPLETED", "CANCELLED")))
        name = _name_fragment(text)
        if name:
            q = q.join(Client, Client.id == S.client_id).filter(Client.organization_id == org, Client.name.icontains(name, autoescape=True))
    total = q.count()
    rows = q.order_by(S.scheduled_start.is_(None), S.scheduled_start, S.id.desc()).limit(MAX_ROWS).all()
    return _listing("service call", rows, total, _call_line,
                    lambda o: _link(f"Open {o.number}", "service_work_orders.detail", order_id=o.id),
                    "No service call matches that." if (number or _name_fragment(text)) else "There are no open service calls.")


def _field_calls(org: str, user) -> dict:
    from app.models.service_work_order import ServiceWorkOrder as S

    q = S.query.filter(S.organization_id == org, S.assigned_user_id == user.id, S.status.notin_(("COMPLETED", "CANCELLED")))
    total = q.count()
    rows = q.order_by(S.scheduled_start.is_(None), S.scheduled_start, S.id).limit(MAX_ROWS).all()
    res = _listing("call", rows, total, _call_line, lambda o: None, "You have no open calls assigned to you.")
    res["links"] = _links(_link("Open today's work", "field.today"))
    return res


# ------------------------------------------------------------------------------------------------ quick quotes
def _quotes(org: str, text: str, number: Optional[str]) -> dict:
    from app.models import Client
    from app.models.quick_quote import QuickQuote as Q

    q = Q.query.filter(Q.organization_id == org)
    lower = text.lower()
    if number:
        q = q.filter(db_upper(Q.number) == number.upper())
    else:
        if re.search(r"\b(today|tomorrow)\b", lower):
            from datetime import timedelta
            from app.services.local_time import local_input_to_utc, local_today
            day = local_today() + timedelta(days=int("tomorrow" in lower))
            q = q.filter(S.scheduled_start >= local_input_to_utc(day.isoformat()),
                         S.scheduled_start < local_input_to_utc((day + timedelta(days=1)).isoformat()))
        if re.search(r"\bmy\b", lower):
            q = q.filter(S.assigned_user_id == current_user.id)
        statuses = [k for k, words in (("DRAFT", ("draft",)), ("SENT", ("sent", "waiting", "open", "pending")),
                                       ("ACCEPTED", ("accepted", "approved")), ("DECLINED", ("declined", "rejected")),
                                       ("CONVERTED", ("converted", "booked"))) if any(w in lower for w in words)]
        if statuses:
            q = q.filter(Q.status.in_(statuses))
        name = _name_fragment(text)
        if name:
            q = q.join(Client, Client.id == Q.client_id).filter(Client.organization_id == org, Client.name.icontains(name, autoescape=True))
    total = q.count()
    rows = q.order_by(Q.id.desc()).limit(MAX_ROWS).all()
    return _listing("quick quote", rows, total, lambda r: f"{r.number} {r.summary} ({r.status.title()})",
                    lambda r: _link(f"Open {r.number}", "service_work_orders.quote_detail", quote_id=r.id),
                    "No quick quote matches that.")


# ------------------------------------------------------------------------------------------------ invoices
def _invoices(org: str, text: str, number: Optional[str]) -> dict:
    from decimal import Decimal

    from app.models import Client
    from app.models.accounting import CustomerInvoice as C
    from app.models.service_job import ServiceJobInvoice as J

    lower = text.lower()
    unpaid = bool(re.search(r"\b(unpaid|owing|owe|owed|outstanding|balance|receivable)\b", lower))
    name = "" if number else _name_fragment(text)
    cq = C.query.filter(C.organization_id == org, C.status != "VOID")
    jq = J.query.filter(J.organization_id == org, J.status != "VOID")
    if number:
        cq = cq.filter(db_upper(C.number) == number.upper())
        jq = jq.filter(db_upper(J.number) == number.upper())
    else:
        if unpaid:
            cq = cq.filter(C.status.in_(("SENT", "PARTLY_PAID")))
            jq = jq.filter(J.status == "SENT")
        if not unpaid and re.search(r"\bpaid\b", lower):
            cq = cq.filter(C.status == "PAID")
            jq = jq.filter(J.status == "PAID")
        if name:
            cq = cq.join(Client, Client.id == C.client_id).filter(Client.organization_id == org, Client.name.icontains(name, autoescape=True))
            jq = jq.filter(J.billed_to_name.icontains(name, autoescape=True))
    items = [("C", r) for r in cq.order_by(C.id.desc()).limit(MAX_ROWS).all()] + \
            [("J", r) for r in jq.order_by(J.id.desc()).limit(MAX_ROWS).all()]
    total = cq.count() + jq.count()
    items = items[:MAX_ROWS]
    if not items:
        return _out("No invoice matches that.")

    def money(v) -> str:
        return f"${Decimal(v):,.2f}"

    lines, links = [], []
    for kind, r in items:
        balance = Decimal(r.total) - Decimal(r.amount_paid)
        lines.append(f"- {r.number} ({str(r.status).replace('_', ' ').title()}): total {money(r.total)}, paid {money(r.amount_paid)}, "
                     f"balance {money(balance)}")
        links.append(_link(f"Open {r.number}", "accounting.invoice", invoice_id=r.id) if kind == "C"
                     else _link(f"Open the call for {r.number}", "service_work_orders.detail", order_id=r.work_order_id))
    more = f" (showing {len(items)})" if total > len(items) else ""
    return _out(f"{total} invoice{'' if total == 1 else 's'}{more}:\n" + "\n".join(lines), _links(*links))


# ------------------------------------------------------------------------------------------------ projects
def _projects(org: str, text: str, number: Optional[str]) -> dict:
    from app.models import Client, Project as P

    q = P.query.filter(P.organization_id == org)
    if number:
        q = q.filter(db_upper(P.project_number) == number.upper())
    else:
        name = _name_fragment(text) or " ".join(w for w in _words(text) if w not in {"project", "projects", "job", "jobs", "site", "sites", "lookup"})
        if not name:
            q = q.filter(P.operating_state == "ACTIVE")
        else:
            q = q.outerjoin(Client, Client.id == P.client_id).filter(
                (P.name.icontains(name, autoescape=True)) | (Client.name.icontains(name, autoescape=True) & (Client.organization_id == org)))
    total = q.count()
    rows = q.order_by(P.id.desc()).limit(MAX_ROWS).all()
    return _listing("project", rows, total,
                    lambda r: f"{r.project_number or 'No number'} {r.name} ({r.status}, {'closed' if r.operating_state == 'CLOSED' else 'active'})",
                    lambda r: _link(f"Open {r.name}", "projects.view_project", id=r.id), "No project matches that.")


# ------------------------------------------------------------------------------------------------ how-to
def _howto(text: str, field_only: bool) -> dict:
    from app.models.training import PATHWAY_CONTRACTOR, PATHWAY_FIELD_CREW, ROLE_FIELD, ROLE_OFFICE
    from app.training import content as C
    from app.training.service import enabled

    words = set(_words(text))
    if not words:
        return _out(_HELP)
    pairs = C.lessons_for(PATHWAY_FIELD_CREW, ROLE_FIELD) if field_only else C.lessons_for(PATHWAY_CONTRACTOR, ROLE_OFFICE)
    scored = []
    for module, lesson in pairs:
        if "not yet live" in f"{lesson.title} {lesson.what}".lower():      # a preview of something that is not live is no how-to
            continue
        title_words = set(_words(lesson.title))
        body_words = set(_words(f"{lesson.what} {module.title}"))
        score = 3 * len(words & title_words) + len(words & body_words)
        if score:
            scored.append((score, lesson))
    if not scored:
        return _out("I don't have a how-to for that. " + _HELP)
    scored.sort(key=lambda x: (-x[0], x[1].key))
    best = scored[0][1]
    steps = "\n".join(f"{i}. {s.where}: {s.do}" for i, s in enumerate(best.steps[:5], 1))
    others = [lesson.title for _s, lesson in scored[1:3]]
    body = f"{best.title}. {best.what}\n{steps}" + (f"\nAlso: {'; '.join(others)}." if others else "")
    links = []
    if enabled():
        links = _links(*(_link(lesson.title, "training.lesson", key=lesson.key, step=0) for _s, lesson in scored[:3]))
    return _out(body, links)


def db_upper(column):
    from sqlalchemy import func
    return func.upper(column)
