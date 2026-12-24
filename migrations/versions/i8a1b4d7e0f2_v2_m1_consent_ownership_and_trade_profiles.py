"""V2 wave M1 (in progress): consent-version company ownership and Trade Profiles

Revision ID: i8a1b4d7e0f2
Revises: h7f0a3c6d9e1
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa

revision = "i8a1b4d7e0f2"
down_revision = "h7f0a3c6d9e1"
branch_labels = None
depends_on = None

# The existing production consent texts are all Brayman's own wording; they are bound to the Brayman organisation by this
# explicit mapping and nothing else is inferred. The synthetic training text stays platform-owned (NULL).
BRAYMAN_ORG_ID = "ORG-001"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    cols = {c["name"] for c in inspector.get_columns("signing_consent_versions")}
    if "organization_id" not in cols:
        with op.batch_alter_table("signing_consent_versions") as batch_op:
            batch_op.add_column(sa.Column("organization_id", sa.String(50), nullable=True))
            batch_op.create_foreign_key("fk_signing_consent_versions_organization_id", "organizations",
                                        ["organization_id"], ["id"], ondelete="RESTRICT")
            batch_op.create_index("ix_signing_consent_versions_organization_id", ["organization_id"])
            batch_op.drop_constraint("uq_signing_consent_versions_version_code", type_="unique")
            batch_op.create_unique_constraint("uq_signing_consent_versions_org_version_code",
                                              ["organization_id", "version_code"])
        op.create_index("uq_signing_consent_versions_platform_code", "signing_consent_versions", ["version_code"],
                        unique=True, sqlite_where=sa.text("organization_id IS NULL"),
                        postgresql_where=sa.text("organization_id IS NULL"))
        has_org = bind.execute(sa.text("SELECT 1 FROM organizations WHERE id = :i"), {"i": BRAYMAN_ORG_ID}).first()
        if has_org:
            bind.execute(sa.text(
                "UPDATE signing_consent_versions SET organization_id = :i "
                "WHERE authority_class = 'PRODUCTION' AND organization_id IS NULL"), {"i": BRAYMAN_ORG_ID})

    if "trade_profiles" not in tables:
        op.create_table(
            "trade_profiles",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("key", sa.String(40), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.String(500), nullable=True),
            sa.Column("config_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("key", name="uq_trade_profiles_key"),
        )
    if "organization_trade_profiles" not in tables:
        op.create_table(
            "organization_trade_profiles",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
                      nullable=False),
            sa.Column("trade_profile_id", sa.Integer(), sa.ForeignKey("trade_profiles.id", ondelete="RESTRICT"),
                      nullable=False),
            sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("active_from", sa.Date(), nullable=False),
            sa.Column("active_to", sa.Date(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"),
                      nullable=True),
            sa.UniqueConstraint("organization_id", "trade_profile_id", "active_from",
                                name="uq_org_trade_profiles_org_trade_from"),
        )
        op.create_index("ix_org_trade_profiles_org", "organization_trade_profiles", ["organization_id"])

    _m1_company_admin(bind, sa.inspect(bind))


def downgrade():
    # Expansion only: no destructive downgrade (V2 directive). Recover into a separate verified copy instead.
    pass


def _m1_company_admin(bind, insp):
    """Company lifecycle column and event trail, customer contacts and locations. New tables are empty; existing customers
    are not copied into them (their own name, email, phone and address stay on clients, untouched)."""
    org_cols = {c["name"] for c in insp.get_columns("organizations")}
    if "lifecycle_status" not in org_cols:
        with op.batch_alter_table("organizations") as batch:
            batch.add_column(sa.Column("lifecycle_status", sa.String(20), nullable=False, server_default="ACTIVE"))
    tables = set(insp.get_table_names())
    if "organization_lifecycle_events" not in tables:
        op.create_table(
            "organization_lifecycle_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
                      nullable=False),
            sa.Column("from_status", sa.String(20), nullable=False),
            sa.Column("to_status", sa.String(20), nullable=False),
            sa.Column("reason", sa.String(500), nullable=True),
            sa.Column("changed_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"),
                      nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint(
                "from_status IN ('ACTIVE','SUSPENDED','ARCHIVED') AND to_status IN ('ACTIVE','SUSPENDED','ARCHIVED')",
                name="ck_organization_lifecycle_events_status"),
        )
        op.create_index("ix_organization_lifecycle_events_org", "organization_lifecycle_events", ["organization_id"])
    if "client_contacts" not in tables:
        op.create_table(
            "client_contacts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
                      nullable=False),
            sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("name", sa.String(150), nullable=False),
            sa.Column("role_title", sa.String(120), nullable=True),
            sa.Column("email", sa.String(150), nullable=True),
            sa.Column("phone", sa.String(50), nullable=True),
            sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_client_contacts_org", "client_contacts", ["organization_id"])
        op.create_index("ix_client_contacts_client", "client_contacts", ["client_id"])
    if "client_locations" not in tables:
        op.create_table(
            "client_locations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
                      nullable=False),
            sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("label", sa.String(120), nullable=False),
            sa.Column("street_address", sa.String(255), nullable=True),
            sa.Column("unit", sa.String(60), nullable=True),
            sa.Column("city", sa.String(160), nullable=True),
            sa.Column("province_state", sa.String(120), nullable=True),
            sa.Column("postal_code", sa.String(20), nullable=True),
            sa.Column("country", sa.String(120), nullable=True),
            sa.Column("is_billing", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_service", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("access_notes", sa.Text(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_client_locations_org", "client_locations", ["organization_id"])
        op.create_index("ix_client_locations_client", "client_locations", ["client_id"])


    if "scoped_settings" not in tables:
        op.create_table(
            "scoped_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("setting_key", sa.String(120), nullable=False),
            sa.Column("scope_type", sa.String(20), nullable=False),
            sa.Column("scope_ref", sa.String(120), nullable=False),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
                      nullable=True),
            sa.Column("trade_key", sa.String(40), nullable=True),
            sa.Column("value_json", sa.Text(), nullable=False),
            sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("setting_key", "scope_type", "scope_ref", name="uq_scoped_settings_key_scope"),
            sa.CheckConstraint("scope_type IN ('PLATFORM','COMPANY','COMPANY_TRADE')", name="ck_scoped_settings_scope"),
        )
        op.create_index("ix_scoped_settings_org", "scoped_settings", ["organization_id"])

    if "user_totp_credentials" not in tables:
        op.create_table(
            "user_totp_credentials",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, unique=True),
            sa.Column("secret_sealed", sa.Text(), nullable=False),
            sa.Column("confirmed_at", sa.DateTime(), nullable=True),
            sa.Column("last_used_step", sa.Integer(), nullable=True),
            sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("locked_until", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
    if "user_recovery_codes" not in tables:
        op.create_table(
            "user_recovery_codes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("code_hash", sa.String(255), nullable=False),
            sa.Column("used_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_user_recovery_codes_user", "user_recovery_codes", ["user_id"])

    if "stored_objects" not in tables:
        op.create_table(
            "stored_objects",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
                      nullable=False),
            sa.Column("storage_backend", sa.String(20), nullable=False),
            sa.Column("storage_key", sa.String(500), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("byte_size", sa.Integer(), nullable=False),
            sa.Column("media_type", sa.String(120), nullable=True),
            sa.Column("source_table", sa.String(80), nullable=True),
            sa.Column("source_id", sa.String(80), nullable=True),
            sa.Column("verified_at", sa.DateTime(), nullable=True),
            sa.Column("relocated_from_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("storage_backend", "storage_key", name="uq_stored_objects_backend_key"),
            sa.CheckConstraint("storage_backend IN ('LOCAL_DISK','OBJECT_STORE')", name="ck_stored_objects_backend"),
            sa.CheckConstraint("byte_size >= 0", name="ck_stored_objects_size"),
        )
        op.create_index("ix_stored_objects_org", "stored_objects", ["organization_id"])
        op.create_index("ix_stored_objects_source", "stored_objects", ["organization_id", "source_table", "source_id"])
