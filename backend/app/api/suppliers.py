from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.supplier import Supplier
from app.schemas.supplier import SupplierCreate, SupplierRead

router = APIRouter(prefix="/suppliers", tags=["suppliers"])


# POST /suppliers — moved to app/api/write_v2.py::create_supplier_v2 as part
# of Phase 3.6e Step 4. The V2 replacement stamps organization_id from the
# authenticated buyer TenantContext (A8 buyer-owned vendor master design).


# GET /suppliers — moved to app/api/read_v2.py::list_suppliers_v2 (Phase
# 3.6e-06C). The V2 replacement filters by the authenticated buyer
# tenant's organization_id (A8 buyer-owned vendor master).
