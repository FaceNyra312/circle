from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    bot_token: str
    webapp_url: str = "http://127.0.0.1:5174"
    debug: bool = False
    browser_demo: bool = False
    bot_enabled: bool = False
    admin_ids: str = ""
    app_name: str = "Circle"
    channel_id: str = ""
    channel_url: str = ""
    bot_username: str = "GiftWorld_agent"
    init_data_max_age: int = 21600
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'circle.db'}"

    @property
    def admin_id_set(self) -> frozenset[int]:
        out: set[int] = set()
        for part in self.admin_ids.split(","):
            part = part.strip()
            if part.isdigit():
                out.add(int(part))
        return frozenset(out)


settings = Settings()
