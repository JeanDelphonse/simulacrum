from app.models.user import User
from app.models.resume import Resume
from app.models.simulation import Simulation, SimulationLayer, IncomeStream
from app.models.collaboration import Collaboration, CollabActivity
from app.models.platform_settings import PlatformSetting
from app.models.ai_interaction import AIInteraction
from app.models.audit_log import AuditLog
from app.models.agent_action import AgentAction
from app.models.agent_context import AgentContext
from app.models.artifact import (
    PrefillCorrection, ArtifactVersion, ArtifactBundle,
    ArtifactDependency, BundleTypeConfig,
)
from app.models.partner import (
    ReferralPartner, ReferralSignup, Commission, PartnerPayout,
    AdvisorAccess, AdvisorNote, AdvisorFlag, ReferralInvitation,
)
from app.models.layer6 import (
    Layer6Config, Layer6Cycle, Layer6ActionQueue,
    Layer6Outcome, Layer6Momentum, Layer6ExecutionLog, Layer6ShareToken,
)
from app.models.profile import UserProfile, SimulationVisibility, ProfileInquiry, UserSession
from app.models.feedback import UserFeedback
from app.models.resume_consent import ResumeConsent
from app.models.contact import Contact, ContactActivity
from app.models.income import LayerIncomeRecord
from app.models.chat import SimulationChatMessage, SimiConversation, SimiMessage
from app.models.integration import UserIntegration, EmailCampaign
from app.models.signing import SigningDocument
from app.models.published_page import PublishedPage
from app.models.notification import Notification, NotificationPreference
from app.models.bio_page import BioPage, BioChatSession, BioChatMessage
from app.models.bio_privacy import BioAccessRequest, BioAccessGrant, BioAccessRule
from app.models.integration_signal import IntegrationSignal
from app.models.layer6 import ActionItem, CyclePosteriorSnapshot
from app.models.outreach_email import EmailLog, EmailSuppression
from app.models.outreach_campaign import (
    OutreachTemplate, OutreachEnrollment, OutreachSend,
)
from app.models.action_step import ActionStep
from app.models.social import (
    BioPageLike, UserConnection, ActivityEvent,
    PlatformChat, PlatformChatMessage,
)
from app.models.sme import SimiSME, ExpertiseCategory, SmeRecommendation, SmeAccessLog, SmeMeetingRequest, SmeScheduledMeeting
from app.models.corporate import (
    CorporateAccount, CorporateEmployee, CreditRedemption, OrgInvoice, OrgSmePod,
)
from app.models.admin_prospect import (
    AdminProspect, AdminProspectTouch, AdminStageRule,
)
from app.models.discovery import DiscoveryProfile, DiscoveryCandidate
from app.models.job_application import JobApplication
from app.models.calibration import (
    ReferenceDataset, ReferenceDataPoint, CalibrationConfig,
    CalibrationRun, OutcomeReport, CalibrationAudit,
)
from app.models.blog import (
    BlogPost, BlogLike, BlogComment, BlogCommentLike, BlogReport,
)
from app.models.observability import (
    AgentRun, AgentRunTool, AgentEvent, AgentArtifact,
    GuardrailRule, GuardrailPolicy, ObservabilityFlag, AdminAccessAudit,
)
from app.models.peer import (
    AgentShare, PeerInvite, ParameterSuggestion, SuggestionBlend,
    ReciprocityLedger,
)
# Registered here (rather than only imported lazily at the call sites) so the
# discount tables are always on the metadata db.create_all() walks.
from app.models.discount import (
    SimulationDiscount, UserDiscount, UserDiscountRedemption,
)
# Per-agent recipient ledger — registered so db.create_all() builds it.
from app.models.agent_recipient import AgentRecipient
# Agent Execution Layer (EXEC_PLAN P2) — artifact units and verb log.
from app.models.artifact_exec import ArtifactUnit, ArtifactAction
from app.models.agent_plan import (
    ToolRegistry, AgentPlan, PlanStep, AgentAutonomyConfig, ActionApproval, ExecutionRun,
)
from app.models.mail_crm import (
    EmailAccount, AccountExclusion, SyncRun, SenderSignal, ContactFieldSource,
    ContactAccountLink, ReviewItem, UserSuppression, FeatureFlag, UserFeatureOverride,
    ContactDncFlag, FeatureChange,
)
from app.models.enterprise_inquiry import EnterpriseInquiry
from app.models.compliance import LegalText, OutcomeCheckin, ComplianceEvent
from app.models.contact_invite import ContactInvite
from app.models.sme_guide import (
    SmeGuide, UserGuidePref, SmeSession, SmeTurn, SmeBriefing, SkillSuggestion, GoalCard,
    GoalCardAgentChange,
)
from app.models.transition import (
    TransitionCohort, TransitionSeat, CoachingSession, CoachingNote, TransitionOutcome,
)
from app.models.founder import (
    FounderVenture, VentureMember, VentureArtifact, FounderRunMeta,
    EvaluationRun, EvaluationFinding, FindingRating, FounderEvalCache,
    AgentBlueprint, AgentParamOverride, VenturePlanStep, VentureStepEvent, VentureAgentOutput,
    ProofPlan, ProofResult, AlignmentResponse, DecisionRight,
    StartupPage, StartupSlugHistory, StartupPageVisit,
    ComplianceProfile, InvestorLink, InvestorAccess, InvestorUpdate, InvestorProfile,
    InvestorTarget, IntroPath, VentureOutreachAction, FounderAlertRule,
    Competitor, VendorDependency, RegulatoryItem, EnvironmentSignal, StartupPageV2, StartupPageMonth,
)
from app.models.sdva import (
    SdvaRun, SdvaStepLog, SdvaAssumption, SdvaKillRule, SdvaEvidence, SdvaApproval, SdvaListing,
    SdvaTransfer, SdvaTestEvent, SdvaPickRun, SdvaDailyPick,
)
from app.models.run_video import RunVideo, RunVideoEvent, RunVideoClip

__all__ = [
    'User', 'Resume', 'Simulation', 'SimulationLayer', 'IncomeStream',
    'Collaboration', 'CollabActivity', 'PlatformSetting', 'AIInteraction', 'AuditLog',
    'AgentAction', 'AgentContext',
    'PrefillCorrection', 'ArtifactVersion', 'ArtifactBundle',
    'ArtifactDependency', 'BundleTypeConfig',
    'ReferralPartner', 'ReferralSignup', 'Commission', 'PartnerPayout',
    'AdvisorAccess', 'AdvisorNote', 'AdvisorFlag', 'ReferralInvitation',
    'Layer6Config', 'Layer6Cycle', 'Layer6ActionQueue',
    'Layer6Outcome', 'Layer6Momentum', 'Layer6ExecutionLog', 'Layer6ShareToken',
    'UserProfile', 'SimulationVisibility', 'ProfileInquiry', 'UserSession',
    'UserFeedback',
    'ResumeConsent',
    'Contact', 'ContactActivity',
    'LayerIncomeRecord',
    'SimulationChatMessage', 'SimiConversation', 'SimiMessage',
    'UserIntegration', 'EmailCampaign',
    'SigningDocument',
    'PublishedPage',
    'Notification', 'NotificationPreference',
    'BioPage', 'BioChatSession', 'BioChatMessage',
    'BioAccessRequest', 'BioAccessGrant', 'BioAccessRule',
    'IntegrationSignal', 'ActionItem', 'CyclePosteriorSnapshot',
    'EmailLog', 'EmailSuppression',
    'OutreachTemplate', 'OutreachEnrollment', 'OutreachSend',
    'ActionStep',
    'BioPageLike', 'UserConnection', 'ActivityEvent',
    'PlatformChat', 'PlatformChatMessage',
    'SimiSME', 'ExpertiseCategory', 'SmeRecommendation', 'SmeAccessLog', 'SmeMeetingRequest', 'SmeScheduledMeeting',
    'CorporateAccount', 'CorporateEmployee', 'CreditRedemption', 'OrgInvoice', 'OrgSmePod',
    'AdminProspect', 'AdminProspectTouch', 'AdminStageRule',
    'DiscoveryProfile', 'DiscoveryCandidate',
    'JobApplication',
    'ReferenceDataset', 'ReferenceDataPoint', 'CalibrationConfig',
    'CalibrationRun', 'OutcomeReport', 'CalibrationAudit',
    'BlogPost', 'BlogLike', 'BlogComment', 'BlogCommentLike', 'BlogReport',
    'AgentRun', 'AgentRunTool', 'AgentEvent', 'AgentArtifact',
    'GuardrailRule', 'GuardrailPolicy', 'ObservabilityFlag', 'AdminAccessAudit',
    'AgentShare', 'PeerInvite', 'ParameterSuggestion', 'SuggestionBlend',
    'ReciprocityLedger',
    'SimulationDiscount', 'UserDiscount', 'UserDiscountRedemption',
    # Founder Track (FOUNDER_PLAN.md)
    'FounderVenture', 'VentureMember', 'VentureArtifact', 'FounderRunMeta',
    'EvaluationRun', 'EvaluationFinding', 'FindingRating', 'FounderEvalCache',
    'AgentBlueprint', 'AgentParamOverride', 'VenturePlanStep', 'VentureStepEvent', 'VentureAgentOutput',
    'ProofPlan', 'ProofResult', 'AlignmentResponse', 'DecisionRight',
    'StartupPage', 'StartupSlugHistory', 'StartupPageVisit',
    'ComplianceProfile', 'InvestorLink', 'InvestorAccess', 'InvestorUpdate', 'InvestorProfile',
    'InvestorTarget', 'IntroPath', 'VentureOutreachAction', 'FounderAlertRule',
    'RunVideo', 'RunVideoEvent', 'RunVideoClip',
]
