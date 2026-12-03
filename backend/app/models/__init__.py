"""Model registry.

Every model imported here is attached to ``Base.metadata`` and therefore visible to
Alembic autogenerate. Add new models to this file as they are introduced.
"""

from app.models.anomaly_flag import AnomalyFlag, AnomalyMethod, AnomalyStatus
from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck, ComplianceResult
from app.models.document import Document, DocumentParseStatus, DocumentType
from app.models.item_match import ItemMatch, MatchStatus
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.project import Project, ProjectStatus
from app.models.quote_item import QuoteItem
from app.models.review import Review, ReviewDecision
from app.models.supplier import Supplier
from app.models.user import User, UserStatus

__all__ = [
    "AnomalyFlag",
    "AnomalyMethod",
    "AnomalyStatus",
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
    "OrganizationKind",
    "OrganizationMembership",
    "OrganizationStatus",
    "Project",
    "ProjectStatus",
    "QuoteItem",
    "Review",
    "ReviewDecision",
    "Supplier",
    "User",
    "UserStatus",
]
