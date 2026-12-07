from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class BillItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: StrictInt = Field(gt=0)
    quantity: StrictInt = Field(gt=0)


class CreateBillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_uuid: UUID
    bill_type: Literal["counter", "takeaway"]
    initial_items: list[BillItemInput] = Field(default_factory=list)
