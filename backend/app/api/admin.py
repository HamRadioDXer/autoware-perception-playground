from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from ..dependencies import get_db, require_roles
from ..enums import Role
from ..errors import DomainValidationError
from ..models import Student, User, Vehicle
from ..schemas import UserCreate, UserCreatedOut, VehicleCreate, VehicleOut
from ..security import hash_password
from ..services.common import audit


router = APIRouter(prefix="/admin", tags=["admin"])
admin_user = require_roles(Role.ADMIN)


@router.post("/users", status_code=status.HTTP_201_CREATED, response_model=UserCreatedOut)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict[str, object]:
    if payload.role == Role.STUDENT.value and not payload.student_no:
        raise DomainValidationError("STUDENT_NUMBER_REQUIRED", "Student accounts require student_no")
    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        role=payload.role,
        display_name=payload.display_name,
        must_change_password=payload.role == Role.STUDENT.value,
    )
    db.add(user)
    db.flush()
    if payload.role == Role.STUDENT.value:
        db.add(Student(user_id=user.id, student_no=payload.student_no or "", class_name=payload.class_name))
    audit(db, action="USER_CREATED", user_id=actor.id, detail={"new_user_id": user.id, "role": user.role})
    db.commit()
    return {"id": user.id, "username": user.username, "role": user.role, "display_name": user.display_name}


@router.post("/vehicles", status_code=status.HTTP_201_CREATED, response_model=VehicleOut)
def create_vehicle(
    payload: VehicleCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict[str, object]:
    vehicle = Vehicle(code=payload.code, name=payload.name, agent_endpoint=payload.agent_endpoint, enabled=True)
    db.add(vehicle)
    db.flush()
    audit(db, action="VEHICLE_CREATED", user_id=actor.id, detail={"vehicle_id": vehicle.id, "code": vehicle.code})
    db.commit()
    return {"id": vehicle.id, "code": vehicle.code, "name": vehicle.name, "enabled": vehicle.enabled}
