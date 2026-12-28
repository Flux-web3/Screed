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
from screed_api.models.application import (
    Application,
    ApplicationEvent,
    ApplicationInterview,
    ApplicationReminder,
)
from screed_api.models.candidate import (
    CandidateSkill,
    ProfileCertification,
    ProfileChangeEvent,
    ProfileEducation,
    ProfileExperience,
    ProfileLanguage,
    ProfileProject,
    ResumeDocument,
    ResumeExtraction,
)
from screed_api.models.company import Company
from screed_api.models.documents import (
    ApplicationDocument,
    CareerDocument,
    DocumentEvent,
    DocumentVersion,
)
from screed_api.models.job import (
    Job,
    JobDuplicateCandidate,
    JobRecruitmentEvidence,
    JobSource,
    RemovedListing,
)
from screed_api.models.notification import (
    Notification,
    NotificationChannel,
    NotificationTransition,
    TelegramLinkChallenge,
    TelegramLoginRequest,
    TelegramUpdate,
    UserNotificationSettings,
)
from screed_api.models.owner import ApplyClick, UserRole
from screed_api.models.personal import (
    HiddenJob,
    JobMatch,
    JobReport,
    MatchVisit,
    NotInterestedJob,
    PreferenceProfile,
    SavedJob,
    SavedSearch,
    ViewedJob,
)
from screed_api.models.prep import (
    PracticeResponse,
    PracticeSession,
    PrepEvent,
    PrepPlan,
    PrepQuestion,
    PrepTask,
    StarAnswer,
)
from screed_api.models.ratelimit import RateLimitCounter
from screed_api.models.source import Source, SourceRun, SourceRunRejection
from screed_api.models.support import SupportContact
from screed_api.models.worker import ScheduledTask, TaskRun, WorkerHeartbeat

__all__ = [
    "MatchVisit",
    "SupportContact",
    "ApplyClick",
    "UserRole",
    "ResumeExtraction",
    "ResumeDocument",
    "ProfileProject",
    "ProfileLanguage",
    "ProfileExperience",
    "ProfileEducation",
    "ProfileChangeEvent",
    "ProfileCertification",
    "Application",
    "ApplicationEvent",
    "ApplicationInterview",
    "ApplicationReminder",
    "AuthSession",
    "CandidateSkill",
    "AuthToken",
    "Base",
    "Company",
    "Job",
    "JobDuplicateCandidate",
    "JobMatch",
    "JobRecruitmentEvidence",
    "RemovedListing",
    "JobSource",
    "Notification",
    "NotificationChannel",
    "NotificationTransition",
    "PracticeResponse",
    "PracticeSession",
    "PreferenceProfile",
    "PrepEvent",
    "ApplicationDocument",
    "CareerDocument",
    "DocumentEvent",
    "DocumentVersion",
    "PrepPlan",
    "PrepQuestion",
    "PrepTask",
    "StarAnswer",
    "RateLimitCounter",
    "HiddenJob",
    "NotInterestedJob",
    "ViewedJob",
    "SavedJob",
    "SavedSearch",
    "JobReport",
    "ScheduledTask",
    "SecurityAuditEvent",
    "Source",
    "SourceRun",
    "SourceRunRejection",
    "TaskRun",
    "TelegramLinkChallenge",
    "TelegramLoginRequest",
    "TelegramUpdate",
    "User",
    "UserCredential",
    "UserIdentity",
    "UserNotificationSettings",
    "UserProfile",
    "WorkerHeartbeat",
]
