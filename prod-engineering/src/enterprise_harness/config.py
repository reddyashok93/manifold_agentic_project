from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Non-secret runtime settings. Provider SDKs obtain keys from the environment."""

    model_config = SettingsConfigDict(
        env_prefix="HARNESS_", env_file=".env", extra="ignore", frozen=True
    )
    provider: Literal["fake", "openai", "anthropic"] = "fake"
    model: str = "gpt-5.4-mini"
    data_dir: Path = Path(".local")
    max_model_calls: int = Field(default=3, ge=1, le=10)
    input_token_ceiling: int = Field(default=1600, ge=1)
    output_tokens: int = Field(default=400, ge=1)
    total_token_budget: int = Field(default=6000, ge=1)
    call_timeout_seconds: float = Field(default=10, gt=0)
    active_run_seconds: float = Field(default=60, gt=0)
    approval_ttl_seconds: int = Field(default=900, ge=1)

    @property
    def reservation_per_call(self) -> int:
        return self.input_token_ceiling + self.output_tokens
