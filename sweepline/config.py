from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SWEEPLINE_")
    database: str = "postgresql://postgres@127.0.0.1:5433/postgres"
    base_path: str = ""
    web: Path = ROOT / "frontend"
    data: Path = ROOT / "data"
    source_url: str = "https://www.stata-press.com/data/r18/nlswork.dta"
    source_sha256: str = "fa0c8a88dcc3283688b3cbb1197752bf3dc280087b89da36c755bcf98690b98b"
    max_workspaces: int = 20
    max_upload_kb: int = 4096


settings = Settings()
