from typing import List
from sqlmodel import SQLModel, Field


class SagaInstance(SQLModel):
    id: str = Field(primary_key=True)
    saga_name: str
    state: str
    step_index: int = 0
    data: dict
    comp_index: int = -1
    error: str | None = None
    history: List[str] = []
