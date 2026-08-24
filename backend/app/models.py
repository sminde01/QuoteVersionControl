from pydantic import BaseModel
from typing import Optional, List, Dict, Any


class AssemblyCreate(BaseModel):
    pn: str
    name: str = ""


class AssemblyUpdate(BaseModel):
    pn: Optional[str] = None
    name: Optional[str] = None


class RollbackRequest(BaseModel):
    v: int
