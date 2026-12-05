from sqlalchemy.orm import Session

from app.config import settings
from app.models import Staff
from app.service import OWNER_ID


def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID


def is_admin(db: Session, user_id: int) -> bool:
    # Admin is only the owner and ids the owner granted. Env lists cannot open the panel.
    if user_id == OWNER_ID:
        return True
    return db.get(Staff, user_id) is not None
