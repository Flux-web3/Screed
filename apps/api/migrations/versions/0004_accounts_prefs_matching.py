"""Batch 3: accounts, identity, sessions, profiles, preferences, saved jobs, matches.

Tables: users, user_identities, user_credentials, auth_sessions, auth_tokens,
security_audit_events, user_profiles, preference_profiles, saved_jobs,
job_matches.

Additive. ``jobs.content_changed_at`` is backfilled from ``updated_at`` so the
existing catalogue gets a valid job version for match staleness checks. The
downgrade drops every Batch 3 table (and with it all user data) — run it only
on disposable databases.

Revision ID: 0004_accounts_prefs_matching
Revises: 0003_intelligence_search_worker
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_accounts_prefs_matching"
down_revision: str | None = "0003_intelligence_search_worker"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _jsonb() -> postgresql.JSONB:
    return postgresql.JSONB(astext_type=sa.Text())


def _uuid_pk() -> sa.Column:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def _ts(name: str, *, nullable: bool = True, default_now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()") if default_now else None,
        nullable=nullable,
    )


def _user_fk(table: str, *, ondelete: str = "CASCADE") -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["user_id"], ["users.id"], name=f"fk_{table}_user_id_users", ondelete=ondelete
    )


def upgrade() -> None:
    # --- jobs: material-change version ------------------------------------
    op.add_column(
        "jobs",
        sa.Column(
            "content_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
    )
    op.execute("UPDATE jobs SET content_changed_at = updated_at")
    op.alter_column("jobs", "content_changed_at", nullable=False)
    op.create_index("ix_jobs_content_changed_at", "jobs", ["content_changed_at"])

    # --- users and identities ---------------------------------------------
    op.create_table(
        "users",
        _uuid_pk(),
        sa.Column("status", sa.String(16), server_default=sa.text("'active'"), nullable=False),
        _ts("status_changed_at"),
        _ts("last_login_at"),
        _ts("created_at", nullable=False, default_now=True),
        _ts("updated_at", nullable=False, default_now=True),
        sa.CheckConstraint("status IN ('active', 'disabled')", name="ck_users_valid_status"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
    )
    op.create_table(
        "user_identities",
        _uuid_pk(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("provider_subject", sa.String(320), nullable=False),
        _ts("verified_at"),
        _ts("last_used_at"),
        _ts("created_at", nullable=False, default_now=True),
        sa.CheckConstraint(
            "provider IN ('email', 'telegram', 'oauth')", name="ck_user_identities_valid_provider"
        ),
        _user_fk("user_identities"),
        sa.PrimaryKeyConstraint("id", name="pk_user_identities"),
        sa.UniqueConstraint("provider", "provider_subject", name="uq_user_identities_subject"),
    )
    op.create_index(
        "uq_user_identities_one_per_provider",
        "user_identities",
        ["user_id", "provider"],
        unique=True,
        postgresql_where=sa.text("provider <> 'oauth'"),
    )
    op.create_table(
        "user_credentials",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        _ts("password_changed_at", nullable=False, default_now=True),
        sa.Column("failed_login_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _ts("locked_until"),
        _ts("updated_at", nullable=False, default_now=True),
        sa.CheckConstraint(
            "failed_login_count >= 0", name="ck_user_credentials_nonnegative_failed_login_count"
        ),
        _user_fk("user_credentials"),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_credentials"),
    )
    op.create_table(
        "auth_sessions",
        _uuid_pk(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        _ts("created_at", nullable=False, default_now=True),
        _ts("expires_at", nullable=False),
        _ts("last_used_at", nullable=False),
        _ts("revoked_at"),
        sa.Column("revoked_reason", sa.String(40)),
        sa.Column("client_label", sa.String(60)),
        _user_fk("auth_sessions"),
        sa.PrimaryKeyConstraint("id", name="pk_auth_sessions"),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])
    op.create_table(
        "auth_tokens",
        _uuid_pk(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("identity_id", sa.Uuid()),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        _ts("created_at", nullable=False, default_now=True),
        _ts("expires_at", nullable=False),
        _ts("consumed_at"),
        sa.CheckConstraint(
            "purpose IN ('email_verification', 'password_reset')",
            name="ck_auth_tokens_valid_purpose",
        ),
        _user_fk("auth_tokens"),
        sa.ForeignKeyConstraint(
            ["identity_id"],
            ["user_identities.id"],
            name="fk_auth_tokens_identity_id_user_identities",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_auth_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_auth_tokens_token_hash"),
    )
    op.create_index("ix_auth_tokens_user_purpose", "auth_tokens", ["user_id", "purpose"])
    op.create_index("ix_auth_tokens_expires_at", "auth_tokens", ["expires_at"])
    op.create_table(
        "security_audit_events",
        _uuid_pk(),
        sa.Column("user_id", sa.Uuid()),
        sa.Column("event_type", sa.String(48), nullable=False),
        _ts("created_at", nullable=False, default_now=True),
        sa.Column("details", _jsonb(), server_default=sa.text("'{}'"), nullable=False),
        _user_fk("security_audit_events", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_security_audit_events"),
    )
    op.create_index(
        "ix_security_audit_events_user_created",
        "security_audit_events",
        ["user_id", "created_at"],
    )
    op.create_index("ix_security_audit_events_created_at", "security_audit_events", ["created_at"])

    # --- profile ---------------------------------------------------------------
    op.create_table(
        "user_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(80)),
        sa.Column("headline", sa.String(160)),
        sa.Column("summary", sa.Text()),
        sa.Column("years_experience", sa.SmallInteger()),
        sa.Column("country_code", sa.String(2)),
        sa.Column("preferred_locations", _jsonb(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("skills", _jsonb(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("industries", _jsonb(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("education_level", sa.String(16)),
        sa.Column("profile_urls", _jsonb(), server_default=sa.text("'[]'"), nullable=False),
        _ts("created_at", nullable=False, default_now=True),
        _ts("updated_at", nullable=False, default_now=True),
        sa.CheckConstraint(
            "years_experience IS NULL OR (years_experience >= 0 AND years_experience <= 60)",
            name="ck_user_profiles_valid_years_experience",
        ),
        sa.CheckConstraint(
            "education_level IS NULL OR education_level IN "
            "('secondary', 'vocational', 'associate', 'bachelor', 'master', 'doctorate', 'other')",
            name="ck_user_profiles_valid_education_level",
        ),
        _user_fk("user_profiles"),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_profiles"),
    )

    # --- preferences, saved jobs, matches --------------------------------------
    op.create_table(
        "preference_profiles",
        _uuid_pk(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("criteria", _jsonb(), nullable=False),
        sa.Column("notifications", _jsonb(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("matches_fingerprint", sa.String(64)),
        sa.Column("matches_model_version", sa.String(64)),
        _ts("matches_computed_at"),
        _ts("matches_job_watermark"),
        _ts("matches_requested_at"),
        _ts("created_at", nullable=False, default_now=True),
        _ts("updated_at", nullable=False, default_now=True),
        sa.CheckConstraint("version >= 1", name="ck_preference_profiles_positive_version"),
        _user_fk("preference_profiles"),
        sa.PrimaryKeyConstraint("id", name="pk_preference_profiles"),
        sa.UniqueConstraint("user_id", "name", name="uq_preference_profiles_user_name"),
    )
    op.create_index(
        "uq_preference_profiles_one_default",
        "preference_profiles",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_index(
        "ix_preference_profiles_active_refresh",
        "preference_profiles",
        ["is_active", "matches_computed_at"],
    )
    op.create_table(
        "saved_jobs",
        _uuid_pk(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        _ts("saved_at", nullable=False),
        _ts("unsaved_at"),
        _ts("created_at", nullable=False, default_now=True),
        _user_fk("saved_jobs"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_saved_jobs_job_id_jobs", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_saved_jobs"),
        sa.UniqueConstraint("user_id", "job_id", name="uq_saved_jobs_user_job"),
    )
    op.create_index(
        "ix_saved_jobs_user_active",
        "saved_jobs",
        ["user_id", "saved_at", "id"],
        postgresql_where=sa.text("unsaved_at IS NULL"),
    )
    op.create_index("ix_saved_jobs_job_id", "saved_jobs", ["job_id"])
    op.create_table(
        "job_matches",
        _uuid_pk(),
        sa.Column("preference_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.SmallInteger(), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("preference_fingerprint", sa.String(64), nullable=False),
        _ts("job_version", nullable=False),
        sa.Column("explanation", _jsonb(), nullable=False),
        _ts("first_matched_at", nullable=False),
        _ts("computed_at", nullable=False),
        sa.Column("previous_score", sa.SmallInteger()),
        _ts("score_changed_at"),
        sa.CheckConstraint("score >= 0 AND score <= 100", name="ck_job_matches_valid_score"),
        sa.CheckConstraint(
            "category IN ('strong', 'partial', 'weak', 'insufficient_information', 'ineligible')",
            name="ck_job_matches_valid_category",
        ),
        sa.ForeignKeyConstraint(
            ["preference_id"],
            ["preference_profiles.id"],
            name="fk_job_matches_preference_id_preference_profiles",
            ondelete="CASCADE",
        ),
        _user_fk("job_matches"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_job_matches_job_id_jobs", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_matches"),
        sa.UniqueConstraint("preference_id", "job_id", name="uq_job_matches_preference_job"),
    )
    op.create_index(
        "ix_job_matches_preference_score", "job_matches", ["preference_id", "score", "job_id"]
    )
    op.create_index(
        "ix_job_matches_preference_first_matched",
        "job_matches",
        ["preference_id", "first_matched_at"],
    )
    op.create_index("ix_job_matches_user_id", "job_matches", ["user_id"])
    op.create_index("ix_job_matches_job_id", "job_matches", ["job_id"])


def downgrade() -> None:
    for table in (
        "job_matches",
        "saved_jobs",
        "preference_profiles",
        "user_profiles",
        "security_audit_events",
        "auth_tokens",
        "auth_sessions",
        "user_credentials",
        "user_identities",
        "users",
    ):
        op.drop_table(table)
    op.drop_index("ix_jobs_content_changed_at", table_name="jobs")
    op.drop_column("jobs", "content_changed_at")
