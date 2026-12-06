"""Model registry.

Every model imported here is attached to ``Base.metadata`` and therefore visible to
Alembic autogenerate. Add new models to this file as they are introduced.
"""

from app.models.agent_run import ACTIVE_RUN_STATUSES, AgentRun, AgentRunStatus
from app.models.anomaly_flag import AnomalyFlag, AnomalyMethod, AnomalyStatus
from app.models.audit_event import AuditEvent
from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck, ComplianceResult
from app.models.delivery_record import DeliveryRecord
from app.models.document import Document, DocumentParseStatus, DocumentType
from app.models.item_match import ItemMatch, MatchStatus
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.organization_registration import (
    OrganizationRegistration,
    RegistrationStatus,
)
from app.models.project import Project, ProjectStatus
from app.models.project_milestone import ProjectMilestone, ProjectMilestoneItem
from app.models.quote_item import QuoteItem
from app.models.review import Review, ReviewDecision
from app.models.supplier import Supplier
from app.models.supplier_credential import CredentialCategory, SupplierCredential
from app.models.supplier_engagement import (
    AccessStatus,
    DeliveryCommitment,
    ProjectSupplierAccess,
    SupplierMessage,
)
from app.models.user import User, UserStatus

__all__ = [
    "ACTIVE_RUN_STATUSES",
    "AccessStatus",
    "AgentRun",
    "AgentRunStatus",
    "CredentialCategory",
    "DeliveryCommitment",
    "DeliveryRecord",
    "ProjectMilestone",
    "ProjectMilestoneItem",
    "ProjectSupplierAccess",
    "SupplierCredential",
    "SupplierMessage",
    "AnomalyFlag",
    "AnomalyMethod",
    "AnomalyStatus",
    "AuditEvent",
    "BoqItem",
    "ComplianceCheck",
    "ComplianceResult",
    "Document",
    "DocumentParseStatus",
    "DocumentType",
    "ItemMatch",
    "MatchStatus",
    "MembershipRole",
    "Organization",
    "OrganizationInvitation",
    "OrganizationKind",
    "OrganizationMembership",
    "OrganizationRegistration",
    "OrganizationStatus",
    "Project",
    "ProjectStatus",
    "QuoteItem",
    "RegistrationStatus",
    "Review",
    "ReviewDecision",
    "Supplier",
    "User",
    "UserStatus",
]

# Attach the global display-ID allocation hooks once every model is registered.
from app.services.display_id import register_display_id_events  # noqa: E402

register_display_id_events()
