from fastapi import FastAPI, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from app.db import Base, engine, get_db
from app.models import OfficialRecord, AuditEvent
from app.schemas import CheckRequest, RecordCreate, ReviewRequest
from app.config import settings
from app.matching import check_records

app = FastAPI(title="Raqamli himoya API", version="0.1.0",
              description="User-submitted content checks against a human-reviewed source list.")
Base.metadata.create_all(bind=engine)

def require_admin(x_admin_key: str | None):
    if not x_admin_key or x_admin_key != settings.admin_api_key:
        raise HTTPException(status_code=401, detail="Admin authentication required")

@app.get("/health")
def health():
    return {"status": "ok", "service": "raqamli-himoya", "version": "0.1.0"}

@app.post("/check")
def check(payload: CheckRequest, db: Session = Depends(get_db)):
    return check_records(db, payload.input, payload.platform_hint)

@app.post("/admin/records")
def create_record(payload: RecordCreate, x_admin_key: str | None = Header(default=None),
                  db: Session = Depends(get_db)):
    require_admin(x_admin_key)
    data = payload.model_dump()
    if data["source_status"] not in ("pending", "active", "rejected"):
        raise HTTPException(status_code=400, detail="Invalid source_status")
    # New records are forced to pending; activation requires a separate review action.
    data["source_status"] = "pending"
    record = OfficialRecord(**data)
    db.add(record)
    db.flush()
    db.add(AuditEvent(action="record_created_pending", record_id=record.id, actor="admin"))
    db.commit()
    db.refresh(record)
    return {"id": record.id, "source_status": record.source_status}

@app.post("/admin/records/{record_id}/review")
def review_record(record_id: int, payload: ReviewRequest,
                  x_admin_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    require_admin(x_admin_key)
    record = db.get(OfficialRecord, record_id)
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    record.source_status = {"approve": "active", "reject": "rejected", "pending": "pending"}[payload.decision]
    record.reviewer_note = payload.reviewer_note
    db.add(AuditEvent(action=f"record_{payload.decision}d", record_id=record.id, actor="admin",
                      details=payload.reviewer_note))
    db.commit()
    return {"id": record.id, "source_status": record.source_status}
