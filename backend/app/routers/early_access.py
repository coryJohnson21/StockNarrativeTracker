import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.models import EarlyAccessSignup

router = APIRouter(prefix="/early-access", tags=["early-access"])

# Catches typos, not every invalid address: only sending mail proves one works.
_EMAIL = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")


class EarlyAccessRequest(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def normalize(cls, value: str) -> str:
        value = value.strip().lower()
        if len(value) > 254 or not _EMAIL.fullmatch(value):
            raise ValueError("Enter a valid email address")
        return value


@router.post("", status_code=201)
async def request_early_access(body: EarlyAccessRequest, db: AsyncSession = Depends(get_db)):
    """Save an email to the waitlist. A repeat signup gets the same answer as a new
    one, so the form can't be used to find out who is on the list. There is
    deliberately no endpoint that reads the list: the API has no login."""
    await db.execute(
        insert(EarlyAccessSignup).values(email=body.email).on_conflict_do_nothing(index_elements=["email"])
    )
    await db.commit()
    return {"status": "ok"}
