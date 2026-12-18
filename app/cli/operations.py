"""flask reminders ... and flask quickbooks-online ... (Magnificent Seven, 25 Oct 2026).

Operation: docs/operations/end-of-day-reminders.md and docs/operations/quickbooks-online-receipts.md. Both commands are
safe to run as often as a scheduler likes: nothing is sent twice. They print counts only, never a name, number,
amount or token.
"""

from __future__ import annotations

import click
from flask.cli import with_appcontext


@click.group("reminders")
def reminders_cli():
    """End-of-day reminders."""


@reminders_cli.command("send-due")
@with_appcontext
def send_due():
    """Make today's end-of-day reminders for every company whose reminder time has come (once a day each)."""
    from app.services.reminders import send_due as run

    summary = run()
    click.echo(" ".join(f"{k}={v}" for k, v in sorted(summary.items())))


@click.group("quickbooks-online")
def quickbooks_online_cli():
    """QuickBooks Online receipt transfers."""


@quickbooks_online_cli.command("send-waiting")
@with_appcontext
def send_waiting():
    """Send every approved receipt still waiting (only where the company is connected and switched on)."""
    from app.services.quickbooks_online import send_waiting as run

    summary = run()
    click.echo(" ".join(f"{k}={v}" for k, v in sorted(summary.items())))


@quickbooks_online_cli.command("status")
@with_appcontext
def status():
    """Which activation settings the server has (names and yes/no only)."""
    from app.services.quickbooks_online import activation

    act = activation()
    click.echo(f"mode={act['mode']} ready={act['ready']}")
    for name, ok in act["items"]:
        click.echo(f"{name}={'yes' if ok else 'no'}")


@quickbooks_online_cli.command("sync-projects")
@with_appcontext
def sync_projects():
    """Bring every project's QuickBooks Online customer / project and QuickBooks Time job code in step (names and
    active only; matches to confirm and failures are listed for the office). Off unless QBO_PROJECT_SYNC_ENABLED=1."""
    from app.services.accounting_project_sync import sync_all

    summary = sync_all()
    click.echo(" ".join(f"{k}={v}" for k, v in sorted(summary.items())))


@click.group("co-signing")
def co_signing_cli():
    """Follow-up on change orders waiting for a customer signature."""


@click.group("co-review")
def co_review_cli():
    """Follow-up on change orders emailed to the reviewer (Ben) and not yet approved."""


@co_review_cli.command("send-reminders")
@with_appcontext
def send_review_reminders():
    """Email the reviewer again for every change order still waiting on him (every CO_REVIEW_REMINDER_DAYS, default 2)."""
    from app.services.change_order_review import send_due_review_reminders

    summary = send_due_review_reminders()
    click.echo(" ".join(f"{k}={v}" for k, v in sorted(summary.items())))


@co_signing_cli.command("send-reminders")
@with_appcontext
def send_reminders():
    """Remind customers whose change order is still unsigned (does nothing unless CO_SIGNING_REMINDER_DAYS is set)."""
    from app.services.co_signing_followup import send_due_reminders

    summary = send_due_reminders()
    click.echo(" ".join(f"{k}={v}" for k, v in sorted(summary.items())))
