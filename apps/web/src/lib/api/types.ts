/** Friendly names for the generated OpenAPI types (see schema.ts, generated). */
import type { components } from "./schema";

type S = components["schemas"];

export type JobSummary = S["JobSummary"];
export type JobDetail = S["JobDetail"];
export type JobPage = S["JobPage"];
export type Salary = S["Salary"];
export type CompanySummary = S["CompanySummary"];
export type CompanyRef = S["CompanyRef"];
export type Listing = S["Listing"];
export type AccountOut = S["AccountOut"];
export type ProfileOut = S["ProfileOut"];
export type ProfileUpdate = S["ProfileUpdate"];
export type PreferenceOut = S["PreferenceOut"];
export type PreferenceCreate = S["PreferenceCreate"];
export type PreferenceReplace = S["PreferenceReplace"];
export type Criteria = S["Criteria"];
export type MatchingState = S["MatchingState"];
export type MatchSummary = S["MatchSummary"];
export type MatchDetail = S["MatchDetail"];
export type RecommendationPage = S["RecommendationPage"];
export type RecalculationOut = S["RecalculationOut"];
export type SavedJobOut = S["SavedJobOut"];
export type SavedJobPage = S["SavedJobPage"];
export type AlertSettingsOut = S["AlertSettingsOut"];
export type AlertSettingsUpdate = S["AlertSettingsUpdate"];
export type NotificationOut = S["NotificationOut"];
export type NotificationPage = S["NotificationPage"];
export type TelegramStatus = S["TelegramStatus"];
export type TelegramLink = S["TelegramLink"];
export type SessionToken = S["SessionToken"];
export type Accepted = S["Accepted"];

export type WorkMode = "remote" | "hybrid" | "on_site";
export type SavedSearchOut = S["SavedSearchOut"];
export type SearchQuery = S["SearchQuery"];

export type ApplicationOut = S["ApplicationOut"];
export type ApplicationDetail = S["ApplicationDetail"];
export type ApplicationPage = S["ApplicationPage"];
export type ApplicationCreate = S["ApplicationCreate"];
export type ApplicationUpdate = S["ApplicationUpdate"];
export type ApplicationOverview = S["Overview"];
export type ApplicationAnalytics = S["Analytics"];
export type ApplicationRate = S["Rate"];
export type InterviewOut = S["InterviewOut"];
export type ApplicationEventOut = S["EventOut"];
export type ApplicationReminderOut = S["ReminderOut"];
export type JobApplicationStatus = S["JobApplicationStatus"];

export type ProfileRecord = S["RecordOut"];
export type ProfileSkill = S["SkillOut"];
export type SkillEvidence = S["EvidenceOut"];
export type ResumeOut = S["ResumeOut"];
export type ResumeDetail = S["ResumeDetailOut"];
export type ResumeItem = S["ExtractionOut"];
export type ProfileOverview = S["OverviewOut"];
export type PrepOverview = S["PrepOverviewOut"];
export type PrepPlan = S["PrepPlanOut"];
export type PrepPlanDetail = S["PrepPlanDetailOut"];
export type PrepQuestion = S["PrepQuestionOut"];
export type PrepTask = S["PrepTaskOut"];
export type PrepProgress = S["PrepProgress"];
export type StarAnswer = S["StarAnswerOut"];
export type PracticeSession = S["PracticeSessionOut"];
export type PracticeSessionDetail = S["PracticeSessionDetailOut"];
export type PracticeResponse = S["PracticeResponseOut"];
