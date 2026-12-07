from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "THONMARABU POS"
    environment: str = "development"
    database_filename: str = "thonmarabu.db"
    session_idle_timeout_minutes: int = Field(default=5, ge=1, le=1440)

    model_config = SettingsConfigDict(env_prefix="THONMARABU_", env_file=".env", extra="ignore")

    @property
    def app_data_dir(self) -> Path:
        """Return the installation's persistent, user-writable data root."""
        import os

        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return base / "ThonmarabuPOS"

    @property
    def data_dir(self) -> Path:
        return self.app_data_dir / "data"

    @property
    def backup_dir(self) -> Path:
        return self.app_data_dir / "backups"

    @property
    def log_dir(self) -> Path:
        return self.app_data_dir / "logs"

    @property
    def config_dir(self) -> Path:
        return self.app_data_dir / "config"

    @property
    def database_path(self) -> Path:
        return self.data_dir / self.database_filename

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.database_path.as_posix()}"


settings = Settings()
