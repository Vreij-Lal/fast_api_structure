from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    database_url: str
    schema_name: str
    env: str
    sumsub_app_token: str
    sumsub_secret: str
    sumsub_user_email: str
    superadmin_email: str
    superadmin_password: str
    jwt_secret_key: str
    algorithm: str
    password_pepper: str
    fx_back_office_token: str
    daman_markets_sumsub_secret: str
    daman_markets_sumsub_app_token: str
    daman_securities_sumsub_secret: str
    daman_securities_sumsub_app_token: str
    daman_seychelles_sumsub_app_token: str
    daman_seychelles_sumsub_secret: str


settings = Settings()
