"""Model registry.

Every model imported here is attached to ``Base.metadata`` and therefore visible to
Alembic autogenerate. Add new models to this file as they are introduced.
"""

from app.models.boq_item import BoqItem
from app.models.document import Document, DocumentParseStatus, DocumentType
from app.models.project import Project, ProjectStatus
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier

__all__ = [
    "BoqItem",
    "Document",
    "DocumentParseStatus",
    "DocumentType",
    "Project",
    "ProjectStatus",
    "QuoteItem",
    "Supplier",
]
