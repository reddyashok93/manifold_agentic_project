from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

CODE = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MEMORY_", env_file=CODE / ".env", extra="ignore"
    )
    pg_port: int = 55439
    admin_password: SecretStr
    app_password: SecretStr
    graph_password: SecretStr
    model_provider: str = "fake"
    model_name: str = "gpt-5.4-mini"
    input_budget: int = Field(default=1100, ge=200)
    output_allowance: int = Field(default=240, ge=1)
    window_size: int = 1600
    safety_margin: int = 128

    def dsn(self, role="app"):
        user, password = {
            "app": ("memory_app", self.app_password),
            "graph": ("graph_runtime", self.graph_password),
            "admin": ("postgres", self.admin_password),
        }[role]
        return make_conninfo(
            host="127.0.0.1",
            port=self.pg_port,
            dbname="memory_lab",
            user=user,
            password=password.get_secret_value(),
            connect_timeout=5,
        )
