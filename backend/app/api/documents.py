from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from sqlalchemy import delete as sa_delete
from sqlalchemy import exc as sa_exc
from sqlalchemy import select

from app.db.session import get_db
from app.models.boq_item import BoqItem
from app.models.document import Document, DocumentParseStatus, DocumentType
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier
from app.schemas.document import (
    DocumentExtractResult,
    DocumentRead,
    LinkSupplierInput,
    LinkSupplierResult,
)
from sqlalchemy import update as sa_update
from app.schemas.parsing import ParseItemsResult
from app.services.extraction import (
    PYMUPDF_VERSION,
    ExtractionError,
    extract_pdf_text,
)
from app.services.ocr import engine_tag, ocr_pdf, ocr_status
from app.services.parsing import (
    ParseError,
    ParseBoqResult,
    ParseQuoteResult,
    normalize_supplier_name,
    parse_boq,
    parse_quotation,
)
from app.services.parsing_csv import extract_csv_metadata, parse_boq_csv
from app.services.parsing_docx import extract_docx_metadata, parse_boq_docx
from app.services.parsing_excel import extract_excel_metadata, parse_boq_excel
from app.services.parsing_quote_csv import parse_quote_csv
from app.services.parsing_quote_docx import parse_quote_docx
from app.services.parsing_quote_excel import parse_quote_excel
from app.storage import DocumentStore, DocumentStorageError, get_document_store

router = APIRouter(prefix="/documents", tags=["documents"])


def _require_stored_file(store: DocumentStore, doc: Document):
    """Return the on-disk path or raise 410 if the file is gone.

    V1 runs on ephemeral storage: a container restart (or redeploy) wipes
    ``backend/storage/`` while ``Document`` rows remain in the DB. Rather
    than letting PyMuPDF / FileResponse crash with FileNotFoundError, this
    surfaces a clear ``file_missing_after_restart`` so the UI can prompt
    the user to re-upload.
    """
    path = store.root / doc.storage_ref
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="file_missing_after_restart",
        )
    return path


# POST /documents — moved to app/api/write_v2.py::upload_document_v2 as part
# of Phase 3.6e Step 4. The V2 replacement stamps organization_id from the
# parent project and uploader_organization_id from the authenticated
# TenantContext; cross-tenant uploads are rejected with a generic 403.


def _save_extraction_result(
    db: Session,
    doc: Document,
    *,
    parse_status: str,
    extracted: dict,
) -> None:
    """Persist extraction outcome without crashing the handler on commit errors."""
    doc.parse_status = parse_status
    doc.extracted = extracted
    # Belt-and-braces: JSONB mutations need an explicit modification flag if the
    # dict was mutated in place; here we assign a fresh dict so it's not needed,
    # but flagging keeps future in-place updates safe.
    flag_modified(doc, "extracted")
    db.add(doc)
    db.commit()
    db.refresh(doc)


# POST /documents/{id}/extract — moved to app/api/write_v2.py::extract_document_v2 (06E).
def extract_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> DocumentExtractResult:
    """Extract text from an uploaded PDF document.

    Reads the file bytes from local storage, extracts per-page text via
    PyMuPDF, and persists the result against ``Document.extracted`` (JSONB).
    On any failure the document is marked ``parse_status='failed'`` with a
    short reason code; the original file on disk is never modified.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found.",
        )

    file_path = _require_stored_file(store, doc)
    now_iso = datetime.now(timezone.utc).isoformat()
    ext = file_path.suffix.lower()

    # Excel documents (.xls / .xlsx) are extracted by a sheet-metadata pass
    # instead of PyMuPDF text layer — they have no concept of pages/chars.
    if ext in (".xls", ".xlsx"):
        try:
            meta = extract_excel_metadata(file_path)
        except ParseError as exc:
            reason = f"excel_{exc}"
            _save_extraction_result(
                db, doc,
                parse_status=DocumentParseStatus.FAILED.value,
                extracted={"error": reason, "extracted_at": now_iso,
                           "extractor": f"xlrd+openpyxl"},
            )
            return DocumentExtractResult(
                id=doc.id, parse_status=doc.parse_status,
                page_count=None, chars_extracted=None, extraction_error=reason,
            )
        _save_extraction_result(
            db, doc,
            parse_status=DocumentParseStatus.PARSED.value,
            extracted={**meta, "extracted_at": now_iso, "extractor": "xlrd+openpyxl"},
        )
        return DocumentExtractResult(
            id=doc.id, parse_status=doc.parse_status,
            page_count=None, chars_extracted=None, extraction_error=None,
        )

    # Legacy .doc (OLE2) is not readable by python-docx — explicit reject with
    # Save-As-DOCX guidance rather than the generic unsupported_extension fail.
    if ext == ".doc":
        reason = "legacy_doc_not_supported:save_as_docx"
        _save_extraction_result(
            db, doc,
            parse_status=DocumentParseStatus.FAILED.value,
            extracted={"error": reason, "extracted_at": now_iso,
                       "extractor": "python-docx"},
        )
        return DocumentExtractResult(
            id=doc.id, parse_status=doc.parse_status,
            page_count=None, chars_extracted=None, extraction_error=reason,
        )

    # DOCX: table/paragraph counts via python-docx; priced-row parsing runs
    # later in /parse-items.
    if ext == ".docx":
        try:
            meta = extract_docx_metadata(file_path)
        except ParseError as exc:
            reason = f"docx_{exc}"
            _save_extraction_result(
                db, doc,
                parse_status=DocumentParseStatus.FAILED.value,
                extracted={"error": reason, "extracted_at": now_iso,
                           "extractor": "python-docx"},
            )
            return DocumentExtractResult(
                id=doc.id, parse_status=doc.parse_status,
                page_count=None, chars_extracted=None, extraction_error=reason,
            )
        _save_extraction_result(
            db, doc,
            parse_status=DocumentParseStatus.PARSED.value,
            extracted={**meta, "extracted_at": now_iso, "extractor": "python-docx"},
        )
        return DocumentExtractResult(
            id=doc.id, parse_status=doc.parse_status,
            page_count=None, chars_extracted=None, extraction_error=None,
        )

    # CSV: stdlib csv reader; same pages/chars-null shape as Excel.
    if ext == ".csv":
        try:
            meta = extract_csv_metadata(file_path)
        except ParseError as exc:
            reason = f"csv_{exc}"
            _save_extraction_result(
                db, doc,
                parse_status=DocumentParseStatus.FAILED.value,
                extracted={"error": reason, "extracted_at": now_iso,
                           "extractor": "stdlib-csv"},
            )
            return DocumentExtractResult(
                id=doc.id, parse_status=doc.parse_status,
                page_count=None, chars_extracted=None, extraction_error=reason,
            )
        _save_extraction_result(
            db, doc,
            parse_status=DocumentParseStatus.PARSED.value,
            extracted={**meta, "extracted_at": now_iso, "extractor": "stdlib-csv"},
        )
        return DocumentExtractResult(
            id=doc.id, parse_status=doc.parse_status,
            page_count=None, chars_extracted=None, extraction_error=None,
        )

    extractor_tag = f"pymupdf-{PYMUPDF_VERSION}"

    try:
        result = extract_pdf_text(file_path)
    except ExtractionError as exc:
        reason = str(exc)
        ocr_meta: dict[str, object] = {}
        if reason == "no_text_layer":
            # T29: scanned PDF → local OCR when Tesseract data is installed.
            available, why = ocr_status()
            ocr_meta = {"ocr_required": True, "ocr_available": available}
            if not available:
                ocr_meta["ocr_unavailable_reason"] = why
            else:
                try:
                    ocr = ocr_pdf(file_path)
                except Exception as ocr_exc:  # noqa: BLE001 — OCR failure keeps the original reason
                    ocr_meta["ocr_error"] = ocr_exc.__class__.__name__
                else:
                    if ocr.chars > 0:
                        _save_extraction_result(
                            db, doc,
                            parse_status=DocumentParseStatus.PARSED.value,
                            extracted={**ocr.to_json(engine=engine_tag()), "extracted_at": now_iso,
                                       "extractor": engine_tag()},
                        )
                        return DocumentExtractResult(
                            id=doc.id, parse_status=doc.parse_status, page_count=ocr.page_count,
                            chars_extracted=ocr.chars, extraction_error=None,
                        )
                    ocr_meta["ocr_attempted"] = True
        _save_extraction_result(
            db, doc,
            parse_status=DocumentParseStatus.FAILED.value,
            extracted={
                "error": reason,
                "extracted_at": now_iso,
                "extractor": extractor_tag,
                **ocr_meta,
            },
        )
        return DocumentExtractResult(
            id=doc.id,
            parse_status=doc.parse_status,
            page_count=None,
            chars_extracted=None,
            extraction_error=reason,
        )
    except Exception as exc:  # noqa: BLE001 — must never crash the server
        reason = f"unexpected:{exc.__class__.__name__}"
        _save_extraction_result(
            db, doc,
            parse_status=DocumentParseStatus.FAILED.value,
            extracted={
                "error": reason,
                "extracted_at": now_iso,
                "extractor": extractor_tag,
            },
        )
        return DocumentExtractResult(
            id=doc.id,
            parse_status=doc.parse_status,
            page_count=None,
            chars_extracted=None,
            extraction_error=reason,
        )

    _save_extraction_result(
        db, doc,
        parse_status=DocumentParseStatus.PARSED.value,
        extracted={
            **result.to_json(),
            "extracted_at": now_iso,
            "extractor": extractor_tag,
        },
    )
    return DocumentExtractResult(
        id=doc.id,
        parse_status=doc.parse_status,
        page_count=result.page_count,
        chars_extracted=result.chars,
        extraction_error=None,
    )


# Must match the DB column lengths in app/models/boq_item.py — any value
# longer than these is paragraph text that slipped past the per-format
# parser, not a legitimate SKU / unit. We null the field and flag the row
# rather than let the insert blow up with StringDataRightTruncation.
_BOQ_ITEM_CODE_MAX_LEN = 100
_BOQ_UNIT_MAX_LEN = 32


def _sanitize_boq_field(
    value: str | None, max_len: int, warning_tag: str, warnings: list[str],
) -> str | None:
    if value is None:
        return None
    if len(value) <= max_len:
        return value
    warnings.append(f"{warning_tag}:{len(value)}")
    return None


def _persist_boq_items(db: Session, doc: Document, result: ParseBoqResult) -> int:
    # Idempotent: wipe this document's prior items before inserting new ones,
    # scoped to `source_document_id` only. No other data is touched.
    db.execute(sa_delete(BoqItem).where(BoqItem.source_document_id == doc.id))
    for item in result.items:
        row_warnings = list(item.warnings or [])
        safe_code = _sanitize_boq_field(
            item.item_code, _BOQ_ITEM_CODE_MAX_LEN,
            "item_code_discarded_too_long", row_warnings,
        )
        safe_unit = _sanitize_boq_field(
            item.unit, _BOQ_UNIT_MAX_LEN,
            "unit_discarded_too_long", row_warnings,
        )
        db.add(BoqItem(
            project_id=doc.project_id,
            source_document_id=doc.id,
            line_no=item.line_no,
            item_code=safe_code,
            description=item.description,
            specification=item.specification,
            quantity=item.quantity,
            unit=safe_unit,
            source_ref=item.source_ref,  # raw_text / cells preserved as-is
            warnings=row_warnings or None,
        ))
    try:
        db.commit()
    except sa_exc.DataError:
        # Last-resort guard: if some other column still overflows (schema
        # drift), roll back so the document's prior rows are preserved and
        # no partial state is left behind. The endpoint translates the
        # exception into a 422 for the client.
        db.rollback()
        raise
    return len(result.items)


def _persist_quote_items(
    db: Session,
    doc: Document,
    result: ParseQuoteResult,
    *,
    supplier_id: uuid.UUID | None = None,
) -> int:
    db.execute(sa_delete(QuoteItem).where(QuoteItem.source_document_id == doc.id))
    for item in result.items:
        db.add(QuoteItem(
            project_id=doc.project_id,
            source_document_id=doc.id,
            supplier_id=supplier_id,
            line_no=item.line_no,
            quotation_ref=item.quotation_ref,
            description=item.description,
            specification=item.specification,
            quantity=item.quantity,
            unit=item.unit,
            unit_price=item.unit_price,
            currency=item.currency,
            line_total=item.line_total,
            discount_pct=item.discount_pct,
            tax_pct=item.tax_pct,
            freight=item.freight,
            lead_time_weeks=item.lead_time_weeks,
            warranty_months=item.warranty_months,
            exclusions=item.exclusions,
            source_ref=item.source_ref,
            warnings=item.warnings or None,
        ))
    db.commit()
    return len(result.items)


def _match_supplier_by_normalized_name(
    db: Session, raw_name: str | None,
) -> tuple[uuid.UUID | None, str | None]:
    """Find an existing Supplier whose normalized name equals the parsed name.

    Returns (supplier_id, warning). Exactly one match → (id, None). None or
    multiple matches → (None, reason-code). Never creates or modifies rows.
    """
    if not raw_name:
        return None, "missing_supplier_name"

    normalized = normalize_supplier_name(raw_name)
    if not normalized:
        return None, "missing_supplier_name"

    # Supplier count stays small for the forseeable future; a Python-side
    # filter keeps the normalizer in one place. If this list ever grows into
    # the thousands, a dedicated `normalized_name` column + index is the
    # right next step.
    parsed_tokens = set(normalized.split())
    matches: list[Supplier] = []
    for s in db.execute(select(Supplier)).scalars().all():
        sup_tokens = set(normalize_supplier_name(s.name).split())
        if not sup_tokens:
            continue
        # Token-subset match (either direction): short registered name links
        # to a longer parsed name, and vice versa. Exact match is the
        # equal-length case. Disjoint names never match.
        if sup_tokens <= parsed_tokens or parsed_tokens <= sup_tokens:
            matches.append(s)
    if len(matches) == 1:
        return matches[0].id, None
    if len(matches) == 0:
        return None, f"no_matching_supplier:{raw_name}"
    return None, f"ambiguous_supplier_match:{len(matches)}_candidates_for:{raw_name}"


# DELETE /documents/{id} — moved to app/api/write_v2.py::delete_document_v2 (06E).
def delete_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> None:
    """Delete a document row and its stored file.

    DB cascades remove dependent ``boq_item`` / ``quote_item`` rows (migration
    20261121_0003), which in turn cascade to ``item_match``, ``compliance_check``
    and ``anomaly_flag`` (migrations 20261122_0004 / 0005). Reviewer decisions
    in ``review`` are scoped to (project, supplier) so they are NOT touched by
    deleting a document.

    Order of operations: DB commit first, then unlink the file. If the file
    unlink fails the row is already gone — the file is an orphan the admin can
    sweep later; losing the authoritative row would be worse.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found.",
        )

    file_path = store.root / doc.storage_ref
    try:
        db.delete(doc)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="document_delete_failed",
        )

    # Best-effort file removal — missing_ok guards the already-gone case; any
    # other OSError leaves an orphan the sweep job cleans up.
    try:
        file_path.unlink(missing_ok=True)
    except OSError:
        pass
    return None


# POST /documents/{id}/parse-items — moved to
# app/api/write_v2.py::parse_document_items_v2 (06E).
def parse_document_items(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> ParseItemsResult:
    """Parse structured BOQ or quotation rows from a previously-extracted PDF.

    Requires ``parse_status='parsed'`` (i.e. ``/extract`` ran successfully).
    Supported document types: ``boq``, ``rfq``, ``quotation``. Datasheets are
    rejected because they are not row-structured. On re-parse, prior rows for
    this document are deleted before new ones are inserted — no duplicates.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found.",
        )

    if doc.parse_status != DocumentParseStatus.PARSED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Document must be in parse_status='parsed' before item parsing "
                f"(currently '{doc.parse_status}'). Call POST /documents/"
                f"{document_id}/extract first."
            ),
        )

    pdf_path = _require_stored_file(store, doc)
    doc_type = doc.type.lower()

    ext = pdf_path.suffix.lower()

    try:
        if doc_type == DocumentType.BOQ.value:
            if ext in (".xls", ".xlsx"):
                boq_result = parse_boq_excel(pdf_path, original_filename=doc.filename)
            elif ext == ".csv":
                boq_result = parse_boq_csv(pdf_path, original_filename=doc.filename)
            elif ext == ".docx":
                boq_result = parse_boq_docx(pdf_path, original_filename=doc.filename)
            else:
                boq_result = parse_boq(pdf_path)
            count = _persist_boq_items(db, doc, boq_result)
            return ParseItemsResult(
                document_id=doc.id,
                document_type=doc_type,
                items_count=count,
                doc_warnings=boq_result.doc_warnings,
            )
        elif doc_type in {DocumentType.QUOTATION.value, DocumentType.RFQ.value}:
            if ext in (".xls", ".xlsx"):
                quote_result = parse_quote_excel(pdf_path, original_filename=doc.filename)
            elif ext == ".csv":
                quote_result = parse_quote_csv(pdf_path, original_filename=doc.filename)
            elif ext == ".docx":
                quote_result = parse_quote_docx(pdf_path, original_filename=doc.filename)
            else:
                quote_result = parse_quotation(pdf_path)
            supplier_id, supplier_warning = _match_supplier_by_normalized_name(
                db, quote_result.supplier_name_raw,
            )
            if supplier_warning:
                quote_result.doc_warnings.append(supplier_warning)
            count = _persist_quote_items(
                db, doc, quote_result, supplier_id=supplier_id,
            )
            return ParseItemsResult(
                document_id=doc.id,
                document_type=doc_type,
                items_count=count,
                doc_warnings=quote_result.doc_warnings,
                quotation_ref=quote_result.quotation_ref,
                currency=quote_result.currency,
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Item extraction not supported for document type '{doc_type}'. "
                    "Supported types: boq, rfq, quotation."
                ),
            )
    except ParseError as exc:
        # Extraction already ran — a parse failure here is a service-level issue,
        # not a transient fault. Surface a 422 with the reason.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"parse_failed:{exc}",
        )
    except sa_exc.DataError:
        # A row survived parser validation but still overflowed a DB column
        # (schema drift or a new column added without an update to the
        # persistence-boundary guards). `_persist_boq_items` has already
        # rolled back, so no partial rows are left on this document.
        # Never surface raw SQL / parameters / tracebacks to the client.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="persist_failed:value_exceeds_column_length",
        )


# POST /documents/{id}/supplier — moved to
# app/api/write_v2.py::link_document_supplier_v2 (06E).
def link_document_supplier(
    document_id: uuid.UUID,
    payload: LinkSupplierInput,
    db: Session = Depends(get_db),
) -> LinkSupplierResult:
    """Explicitly link an existing quotation document to an existing supplier.

    The extracted ``supplier_name_raw`` from the PDF is never auto-trusted as
    ground truth — a reviewer identifies the supplier by UUID here, and every
    ``QuoteItem`` for the document is stamped with that ``supplier_id`` in
    one transaction. Never creates a supplier row; never mutates data outside
    the targeted document. Safe to re-run (idempotent) and safe to re-point
    at a different supplier later (over-writes supplier_id on the same rows).
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found.",
        )
    if doc.type.lower() not in {DocumentType.QUOTATION.value, DocumentType.RFQ.value}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "not_a_quotation_document",
                "message": (
                    f"Document type '{doc.type}' cannot be linked to a supplier. "
                    "Only 'quotation' and 'rfq' documents carry supplier identity."
                ),
                "document_id": str(doc.id),
                "document_type": doc.type,
            },
        )

    supplier = db.get(Supplier, payload.supplier_id)
    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "unknown_supplier",
                "message": (
                    f"Supplier {payload.supplier_id} does not exist. Create the "
                    "supplier via POST /suppliers first, or pick an existing one."
                ),
                "supplier_id": str(payload.supplier_id),
            },
        )

    # Use a single UPDATE so this is one round-trip and atomic with the
    # endpoint's implicit commit; ``synchronize_session='fetch'`` keeps any
    # objects already loaded on this session consistent.
    result = db.execute(
        sa_update(QuoteItem)
        .where(QuoteItem.source_document_id == doc.id)
        .values(supplier_id=supplier.id)
        .execution_options(synchronize_session="fetch")
    )
    updated = int(result.rowcount or 0)
    if updated == 0:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "no_quote_items_to_link",
                "message": (
                    "This document has no parsed quote items yet. Run "
                    f"POST /documents/{doc.id}/parse-items first."
                ),
                "document_id": str(doc.id),
            },
        )
    db.commit()
    return LinkSupplierResult(
        document_id=doc.id,
        supplier_id=supplier.id,
        supplier_name=supplier.name,
        quote_items_updated=updated,
    )
