from pydantic import BaseModel
from typing import Optional, List, Dict, Any


class AssemblyCreate(BaseModel):
    pn: str
    name: str = ""


class RollbackRequest(BaseModel):
    v: int
