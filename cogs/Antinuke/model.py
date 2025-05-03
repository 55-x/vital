import json
from typing import Optional, List, Dict
from pydantic import BaseModel, Field, field_validator, ValidationInfo

class Module(BaseModel):
    status: bool = False
    punishment: Optional[str] = Field(default="ban")
    threshold: Optional[int] = Field(default=3)
    command: Optional[bool] = Field(default=False)

    @field_validator('punishment')
    @classmethod
    def validate_punishment(
        cls,
        v: Optional[str],
        info: ValidationInfo
    ) -> Optional[str]:
        """
        Validate a punishment.
        """

        if info.data.get("status") and v is None:
            raise ValueError(
                "A set punishment is required when enabling antinuke."
            )
        return v
    
class PermissionModule(BaseModel):
    type: str
    permission: str
    punishment: str

class Configuration(BaseModel):
    guild_id: int
    botadd: Module = Field(default_factory=Module)
    webhook: Module = Field(default_factory=Module)
    emoji: Module = Field(default_factory=Module)
    ban: Module = Field(default_factory=Module)
    kick: Module = Field(default_factory=Module)
    channel: Module = Field(default_factory=Module)
    role: Module = Field(default_factory=Module)
    permissions: List[PermissionModule] = Field(default_factory=list)
    whitelist: List[int] = Field(default_factory=list)
    admins: List[int] = Field(default_factory=list)

    @staticmethod
    def convert_row_to_dict(row: Dict) -> Dict:
        result = {}
        for key, value in row.items():
            if key == 'permissions':
                if isinstance(value, str):
                    try:
                        parsed = json.loads(value)
                        if isinstance(parsed, dict):
                            result[key] = [parsed]
                        else:
                            result[key] = parsed if isinstance(parsed, list) else []
                    except json.JSONDecodeError:
                        result[key] = []
                elif isinstance(value, dict):
                    result[key] = [value]
                else:
                    result[key] = value if isinstance(value, list) else []
            elif isinstance(value, str):
                try:
                    result[key] = json.loads(value)
                except json.JSONDecodeError:
                    result[key] = value
            else:
                result[key] = value
        return result