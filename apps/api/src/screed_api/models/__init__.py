"""Import all ORM models so Alembic sees their metadata."""

from screed_api.db.base import Base
from screed_api.models.account import (
    AuthSession,
    AuthToken,
    SecurityAuditEvent,
    User,
    UserCredential,
    UserIdentity,
    UserProfile,
)
from screed_api.models.company import Company
from screed_api.models.job import Job, JobSource
from screed_api.models.personal import JobMatch, PreferenceProfile, SavedJob
from screed_api.models.source import Source, SourceRun, SourceRunRejection
from screed_api.models.worker import ScheduledTask, TaskRun, WorkerHeartbeat

__all__ = [
    "AuthSession",
    "AuthToken",
    "Base",
    "Company",
    "Job",
    "JobMatch",
    "JobSource",
    "PreferenceProfile",
    "SavedJob",
    "ScheduledTask",
    "SecurityAuditEvent",
    "Source",
    "SourceRun",
    "SourceRunRejection",
    "TaskRun",
    "User",
    "UserCredential",
    "UserIdentity",
    "UserProfile",
    "WorkerHeartbeat",
]
