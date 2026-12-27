from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://sentineldq:sentineldq@localhost:5432/sentineldq"
    duckdb_path: str = "/app/data/warehouse.duckdb"
    semantic_layer_dir: str = "/app/semantic_layer"
    llm_api_key: str = ""
    llm_model: str = ""


settings = Settings()
