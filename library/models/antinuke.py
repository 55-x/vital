from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class Module(BaseModel):
    status: bool = False
    punishment: str
    threshold: Optional[int] = None
    command: Optional[bool] = None

class PermissionModule(BaseModel):
    type: str
    status: bool
    permissions: List[str] = Field(default_factory=list)

class Configuration(BaseModel):
    guild_id: int
    botadd: Module
    webhook: Module
    emoji: Module
    ban: Module
    kick: Module
    channel: Module
    role: Module
    permissions: List[PermissionModule] = Field(default_factory=list)
    whitelist: List[int] = Field(default_factory=list)
    admins: List[int] = Field(default_factory=list)