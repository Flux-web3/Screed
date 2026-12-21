"""Candidate profile and resume intelligence.

Additive: structured profile records (experience, education, certifications,
projects, languages, skills with evidence), resume import metadata and the
extracted items awaiting review, and a field-level profile audit trail. Every
row is owned by a user and cascades on account deletion. Resume files are not
stored. ``user_profiles`` gains availability, work authorization and a version;
``applications`` gains the resume and profile version used. The downgrade drops
all of it, which deletes users' structured profile records.

Revision ID: 0012_candidate_profile
Revises: 0011_applications
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_candidate_profile"
down_revision: str | None = "0011_applications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_OLD_EVENT_KINDS = (
    "kind IN ('created', 'status_changed', 'details_updated', 'note_updated', "
    "'follow_up_set', 'follow_up_cleared', 'interview_scheduled', 'interview_updated', "
    "'interview_completed', 'interview_cancelled', 'reminder_added', 'reminder_cancelled')"
)
_NEW_EVENT_KINDS = _OLD_EVENT_KINDS[:-1] + ", 'materials_updated')"


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_application_events_valid_kind"), "application_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_application_events_valid_kind"), "application_events", _NEW_EVENT_KINDS
    )
    op.create_table(
        "profile_change_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("entity", sa.String(length=24), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column(
            "fields",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("via", sa.String(length=12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_change_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_change_events")),
    )
    op.create_index(
        "ix_profile_change_events_user",
        "profile_change_events",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "resume_documents",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("file_type", sa.String(length=8), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("text_sha256", sa.String(length=64), nullable=True),
        sa.Column("page_count", sa.SmallInteger(), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("parser_version", sa.String(length=40), nullable=False),
        sa.Column(
            "warnings",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('parsed', 'failed', 'reviewed')",
            name=op.f("ck_resume_documents_valid_status"),
        ),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_resume_documents_positive_size")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_resume_documents_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_documents")),
        sa.UniqueConstraint("user_id", "content_sha256", name="uq_resume_documents_user_content"),
    )
    op.create_index(
        "ix_resume_documents_user", "resume_documents", ["user_id", "created_at"], unique=False
    )
    op.create_index(
        "ix_resume_documents_user_text",
        "resume_documents",
        ["user_id", "text_sha256"],
        unique=False,
    )
    op.create_table(
        "candidate_skills",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("skill_key", sa.String(length=80), nullable=False),
        sa.Column(
            "aliases",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("proficiency", sa.String(length=16), nullable=True),
        sa.Column("years_experience", sa.Float(), nullable=True),
        sa.Column("last_used_on", sa.Date(), nullable=True),
        sa.Column(
            "evidence",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("verification", sa.String(length=12), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "proficiency IS NULL OR proficiency IN ('beginner', 'intermediate', 'advanced', 'expert')",
            name=op.f("ck_candidate_skills_valid_proficiency"),
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'resume')", name=op.f("ck_candidate_skills_valid_source")
        ),
        sa.CheckConstraint(
            "verification IN ('confirmed', 'unconfirmed')",
            name=op.f("ck_candidate_skills_valid_verification"),
        ),
        sa.CheckConstraint(
            "years_experience IS NULL OR (years_experience >= 0 AND years_experience <= 60)",
            name=op.f("ck_candidate_skills_valid_years"),
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"],
            ["resume_documents.id"],
            name=op.f("fk_candidate_skills_resume_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_candidate_skills_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_skills")),
        sa.UniqueConstraint("user_id", "skill_key", name="uq_candidate_skills_user_skill"),
    )
    op.create_table(
        "profile_certifications",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("issuer", sa.String(length=200), nullable=True),
        sa.Column("issued_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("credential_url", sa.String(length=2048), nullable=True),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('manual', 'resume')", name=op.f("ck_profile_certifications_valid_source")
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"],
            ["resume_documents.id"],
            name=op.f("fk_profile_certifications_resume_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_certifications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_certifications")),
    )
    op.create_index(
        "ix_profile_certifications_user", "profile_certifications", ["user_id"], unique=False
    )
    op.create_table(
        "profile_education",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("institution", sa.String(length=200), nullable=False),
        sa.Column("qualification", sa.String(length=200), nullable=True),
        sa.Column("field_of_study", sa.String(length=200), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("grade", sa.String(length=80), nullable=True),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('manual', 'resume')", name=op.f("ck_profile_education_valid_source")
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"],
            ["resume_documents.id"],
            name=op.f("fk_profile_education_resume_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_education_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_education")),
    )
    op.create_index("ix_profile_education_user", "profile_education", ["user_id"], unique=False)
    op.create_table(
        "profile_experiences",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "achievements",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('manual', 'resume')", name=op.f("ck_profile_experiences_valid_source")
        ),
        sa.CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name=op.f("ck_profile_experiences_valid_dates"),
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"],
            ["resume_documents.id"],
            name=op.f("fk_profile_experiences_resume_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_experiences_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_experiences")),
    )
    op.create_index(
        "ix_profile_experiences_user",
        "profile_experiences",
        ["user_id", "start_date"],
        unique=False,
    )
    op.create_table(
        "profile_languages",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=80), nullable=False),
        sa.Column("language_key", sa.String(length=80), nullable=False),
        sa.Column("proficiency", sa.String(length=16), nullable=True),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "proficiency IS NULL OR proficiency IN ('basic', 'conversational', 'professional', 'native')",
            name=op.f("ck_profile_languages_valid_proficiency"),
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'resume')", name=op.f("ck_profile_languages_valid_source")
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"],
            ["resume_documents.id"],
            name=op.f("fk_profile_languages_resume_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_languages_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_languages")),
        sa.UniqueConstraint("user_id", "language_key", name="uq_profile_languages_user_language"),
    )
    op.create_table(
        "profile_projects",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("url", sa.String(length=2048), nullable=True),
        sa.Column(
            "skills",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('manual', 'resume')", name=op.f("ck_profile_projects_valid_source")
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"],
            ["resume_documents.id"],
            name=op.f("fk_profile_projects_resume_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_projects_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_projects")),
    )
    op.create_index("ix_profile_projects_user", "profile_projects", ["user_id"], unique=False)
    op.create_table(
        "resume_extractions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(length=16), nullable=False),
        sa.Column(
            "payload",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("rule", sa.String(length=40), nullable=False),
        sa.Column("source_excerpt", sa.String(length=300), nullable=True),
        sa.Column("decision", sa.String(length=10), nullable=False),
        sa.Column("applied_record_id", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "decision IN ('pending', 'accepted', 'rejected')",
            name=op.f("ck_resume_extractions_valid_decision"),
        ),
        sa.CheckConstraint(
            "section IN ('contact', 'headline', 'summary', 'experience', 'education', 'certification', 'project', 'skill', 'language')",
            name=op.f("ck_resume_extractions_valid_section"),
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name=op.f("ck_resume_extractions_valid_confidence"),
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"],
            ["resume_documents.id"],
            name=op.f("fk_resume_extractions_resume_id_resume_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_resume_extractions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_extractions")),
    )
    op.create_index(
        "ix_resume_extractions_resume",
        "resume_extractions",
        ["resume_id", "position"],
        unique=False,
    )
    op.create_index(
        "ix_resume_extractions_user_pending",
        "resume_extractions",
        ["user_id"],
        unique=False,
        postgresql_where=sa.text("decision = 'pending'"),
    )
    op.add_column("applications", sa.Column("resume_document_id", sa.Uuid(), nullable=True))
    op.add_column("applications", sa.Column("profile_version", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_applications_resume_document_id_resume_documents"),
        "applications",
        "resume_documents",
        ["resume_document_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("user_profiles", sa.Column("availability", sa.String(length=16), nullable=True))
    op.add_column("user_profiles", sa.Column("available_from", sa.Date(), nullable=True))
    op.add_column(
        "user_profiles",
        sa.Column(
            "work_authorization_countries",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )
    op.add_column(
        "user_profiles",
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_user_profiles_valid_availability"),
        "user_profiles",
        "availability IS NULL OR availability IN "
        "('immediately', 'two_weeks', 'one_month', 'three_months', 'not_looking')",
    )
    op.create_index(
        "ix_applications_resume_document",
        "applications",
        ["resume_document_id"],
        unique=False,
        postgresql_where=sa.text("resume_document_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM application_events WHERE kind = 'materials_updated'")
    op.drop_constraint(
        op.f("ck_application_events_valid_kind"), "application_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_application_events_valid_kind"), "application_events", _OLD_EVENT_KINDS
    )
    op.drop_index("ix_applications_resume_document", table_name="applications")
    op.drop_constraint(op.f("ck_user_profiles_valid_availability"), "user_profiles", type_="check")
    op.drop_column("user_profiles", "version")
    op.drop_column("user_profiles", "work_authorization_countries")
    op.drop_column("user_profiles", "available_from")
    op.drop_column("user_profiles", "availability")
    op.drop_constraint(
        op.f("fk_applications_resume_document_id_resume_documents"),
        "applications",
        type_="foreignkey",
    )
    op.drop_column("applications", "profile_version")
    op.drop_column("applications", "resume_document_id")
    op.drop_index(
        "ix_resume_extractions_user_pending",
        table_name="resume_extractions",
        postgresql_where=sa.text("decision = 'pending'"),
    )
    op.drop_index("ix_resume_extractions_resume", table_name="resume_extractions")
    op.drop_table("resume_extractions")
    op.drop_index("ix_profile_projects_user", table_name="profile_projects")
    op.drop_table("profile_projects")
    op.drop_table("profile_languages")
    op.drop_index("ix_profile_experiences_user", table_name="profile_experiences")
    op.drop_table("profile_experiences")
    op.drop_index("ix_profile_education_user", table_name="profile_education")
    op.drop_table("profile_education")
    op.drop_index("ix_profile_certifications_user", table_name="profile_certifications")
    op.drop_table("profile_certifications")
    op.drop_table("candidate_skills")
    op.drop_index("ix_resume_documents_user_text", table_name="resume_documents")
    op.drop_index("ix_resume_documents_user", table_name="resume_documents")
    op.drop_table("resume_documents")
    op.drop_index("ix_profile_change_events_user", table_name="profile_change_events")
    op.drop_table("profile_change_events")
    # ### end Alembic commands ###
