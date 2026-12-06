"""T29 — Document OCR specialist (agent ``document_ocr``).

The async path for scanned PDFs (the worker runs it; long files exceed the
inline page cap of ``POST /documents/{id}/extract``). It WRITES
``document.extracted``, so it is never exposed on the read-only MCP server.
Only documents whose last extraction failed with ``no_text_layer`` are
touched — a born-digital text layer is never overwritten by OCR text.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm.attributes import flag_modified

from app.models.document import Document, DocumentParseStatus
from app.schemas.envelope import EnvelopeStatus, UnknownField
from app.services.ocr import LOW_QUALITY_THRESHOLD, engine_tag, ocr_pdf, ocr_status
from app.specialists.contract import (
    VERIFICATION_LOCATED,
    SpecialistContext,
    SpecialistInputError,
    SpecialistPayloadBase,
    SpecialistResult,
    clamp_confidence,
    evidence,
)
from app.specialists.registry import SpecialistSpec, register
from app.storage import get_document_store

NAME = "document_ocr"
VERSION = "1.0"
DISCLAIMER = (
    "OCR uses a locally installed Tesseract through PyMuPDF; no cloud service. "
    "OCR text is lower-trust than a native text layer: quality is a heuristic "
    "and low-quality pages require human review before their values are used."
)
ASYNC_MAX_PAGES = 500


class OcrPayload(SpecialistPayloadBase):
    document_id: UUID
    filename: str
    ocr_available: bool
    ocr_unavailable_reason: str | None = None
    page_count: int | None = None
    chars: int | None = None
    mean_quality: float | None = None
    low_quality_pages: list[int] = []
    saved: bool = False


def run(ctx: SpecialistContext, params: dict[str, Any]) -> SpecialistResult:
    project = ctx.project
    assert project is not None
    try:
        doc_id = UUID(str(params["document_id"]))
    except (KeyError, ValueError) as exc:
        raise SpecialistInputError("document_id (UUID) is required") from exc
    doc = ctx.db.get(Document, doc_id)
    if doc is None or doc.project_id != project.id:
        raise SpecialistInputError("document is not part of this project")
    if (doc.extracted or {}).get("error") != "no_text_layer":
        raise SpecialistInputError("OCR runs only on documents whose extraction failed with no_text_layer")

    available, why = ocr_status()
    payload = OcrPayload(organization_id=ctx.organization_id, document_id=doc.id, filename=doc.filename,
                         ocr_available=available)
    if not available:
        payload.ocr_unavailable_reason = why
        payload.human_review_reasons.append("OCR engine unavailable on this server — manual data entry required")
        payload.limitations.append("Install Tesseract with English language data to enable OCR")
        return SpecialistResult(payload=payload, status=EnvelopeStatus.PARTIAL, confidence=clamp_confidence(0),
                                unknowns=[UnknownField(field_name="document_text", reason=why)])

    path = get_document_store().root / doc.storage_ref
    if not path.is_file():
        raise SpecialistInputError("stored file is missing; re-upload the document")
    ocr = ocr_pdf(path, max_pages=ASYNC_MAX_PAGES)
    payload.page_count, payload.chars = ocr.page_count, ocr.chars
    payload.mean_quality, payload.low_quality_pages = ocr.mean_quality, ocr.low_quality_pages
    if ocr.chars == 0:
        payload.human_review_reasons.append("OCR found no text — the scan may be blank or unreadable")
        return SpecialistResult(payload=payload, status=EnvelopeStatus.PARTIAL, confidence=clamp_confidence(0))

    doc.extracted = {**ocr.to_json(engine=engine_tag()),
                     "extracted_at": datetime.now(timezone.utc).isoformat(), "extractor": engine_tag()}
    doc.parse_status = DocumentParseStatus.PARSED.value
    flag_modified(doc, "extracted")
    ctx.db.flush()  # caller commits
    payload.saved = True
    if ocr.low_quality_pages:
        payload.human_review_reasons.append(
            f"Pages {ocr.low_quality_pages} scored below {LOW_QUALITY_THRESHOLD} OCR quality")
    payload.limitations.append(
        "Structured BOQ/quote parsing reads PDF text spans; OCR text supports evidence search but "
        "rows from scanned files may still need manual entry")
    return SpecialistResult(
        payload=payload, status=EnvelopeStatus.OK,
        confidence=clamp_confidence(ocr.mean_quality),
        confidence_note="Mean page OCR-quality heuristic (token shape), not character accuracy",
        evidence=[evidence("document", label=f"{doc.filename} (OCR)", document_id=doc.id,
                           verification=VERIFICATION_LOCATED)],
    )


register(SpecialistSpec(
    name=NAME, mcp_tool=None, version=VERSION, task="T29",
    description="OCR a scanned (no text layer) project PDF with local Tesseract and store page text with quality scores.",
    method="Tesseract via PyMuPDF get_textpage_ocr (300 dpi, eng) + token-shape quality heuristic",
    model_kind="hybrid", local=True, approx_cost_usd="0.00",
    requires_project=True, writes=True, disclaimer=DISCLAIMER, fn=run,
))
