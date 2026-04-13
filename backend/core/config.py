"""
Core configuration management for the Autonomous Government Procurement Intelligence Platform.
Uses Pydantic Settings for type-safe environment variable management.
"""

import os
from functools import lru_cache
from typing import List, Optional
from pydantic import AnyHttpUrl, Field, validator
from pydantic_settings import BaseSettings


class DatabaseSettings(BaseSettings):
    POSTGRES_HOST: str = Field(default="localhost", env="POSTGRES_HOST")
    POSTGRES_PORT: int = Field(default=5432, env="POSTGRES_PORT")
    POSTGRES_DB: str = Field(default="procurement_db", env="POSTGRES_DB")
    POSTGRES_USER: str = Field(default="procurement_user", env="POSTGRES_USER")
    POSTGRES_PASSWORD: str = Field(default="procurement_pass", env="POSTGRES_PASSWORD")

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def sync_database_url(self) -> str:
        return (
            f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    class Config:
        env_file = ".env"
        extra = "allow"


class RedisSettings(BaseSettings):
    REDIS_HOST: str = Field(default="localhost", env="REDIS_HOST")
    REDIS_PORT: int = Field(default=6379, env="REDIS_PORT")
    REDIS_DB: int = Field(default=0, env="REDIS_DB")
    REDIS_PASSWORD: Optional[str] = Field(default=None, env="REDIS_PASSWORD")

    @property
    def redis_url(self) -> str:
        if self.REDIS_PASSWORD:
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    class Config:
        env_file = ".env"
        extra = "allow"


class ElasticsearchSettings(BaseSettings):
    ES_HOST: str = Field(default="localhost", env="ES_HOST")
    ES_PORT: int = Field(default=9200, env="ES_PORT")
    ES_INDEX_RFP: str = Field(default="rfp_opportunities", env="ES_INDEX_RFP")
    ES_USERNAME: Optional[str] = Field(default=None, env="ES_USERNAME")
    ES_PASSWORD: Optional[str] = Field(default=None, env="ES_PASSWORD")

    @property
    def es_url(self) -> str:
        return f"http://{self.ES_HOST}:{self.ES_PORT}"

    class Config:
        env_file = ".env"
        extra = "allow"


class ChromaDBSettings(BaseSettings):
    CHROMA_HOST: str = Field(default="localhost", env="CHROMA_HOST")
    CHROMA_PORT: int = Field(default=8001, env="CHROMA_PORT")
    CHROMA_COLLECTION_RFP: str = Field(default="rfp_chunks", env="CHROMA_COLLECTION_RFP")

    class Config:
        env_file = ".env"
        extra = "allow"


class OllamaSettings(BaseSettings):
    OLLAMA_BASE_URL: str = Field(default="http://localhost:11434", env="OLLAMA_BASE_URL")
    OLLAMA_MODEL: str = Field(default="llama3", env="OLLAMA_MODEL")
    OLLAMA_EMBED_MODEL: str = Field(default="nomic-embed-text", env="OLLAMA_EMBED_MODEL")
    OLLAMA_TIMEOUT: int = Field(default=5, env="OLLAMA_TIMEOUT")
    OLLAMA_TEMPERATURE: float = Field(default=0.1, env="OLLAMA_TEMPERATURE")
    OLLAMA_MAX_TOKENS: int = Field(default=512, env="OLLAMA_MAX_TOKENS")

    class Config:
        env_file = ".env"
        extra = "allow"


class CelerySettings(BaseSettings):
    CELERY_BROKER_URL: str = Field(default="redis://localhost:6379/0", env="CELERY_BROKER_URL")
    CELERY_RESULT_BACKEND: str = Field(default="redis://localhost:6379/0", env="CELERY_RESULT_BACKEND")
    CELERY_TASK_SERIALIZER: str = Field(default="json", env="CELERY_TASK_SERIALIZER")
    CELERY_RESULT_SERIALIZER: str = Field(default="json", env="CELERY_RESULT_SERIALIZER")
    CELERY_ACCEPT_CONTENT: List[str] = Field(default=["json"], env="CELERY_ACCEPT_CONTENT")
    CELERY_TIMEZONE: str = Field(default="UTC", env="CELERY_TIMEZONE")
    CRAWLER_SCHEDULE_HOURS: int = Field(default=6, env="CRAWLER_SCHEDULE_HOURS")

    class Config:
        env_file = ".env"
        extra = "allow"


class CrawlerSettings(BaseSettings):
    SAM_GOV_BASE_URL: str = Field(
        default="https://api.sam.gov/opportunities/v2/search",
        env="SAM_GOV_BASE_URL"
    )
    SAM_GOV_API_KEY: Optional[str] = Field(default=None, env="SAM_GOV_API_KEY")
    NASPO_BASE_URL: str = Field(
        default="https://www.naspovaluepoint.org/portfolio/",
        env="NASPO_BASE_URL"
    )
    SOURCEWELL_BASE_URL: str = Field(
        default="https://www.sourcewell-mn.gov/cooperative-purchasing",
        env="SOURCEWELL_BASE_URL"
    )
    BIDNET_BASE_URL: str = Field(
        default="https://www.bidnetdirect.com/public/solicitations",
        env="BIDNET_BASE_URL"
    )
    DEMANDSTAR_BASE_URL: str = Field(
        default="https://www.demandstar.com/app/opportunities/search",
        env="DEMANDSTAR_BASE_URL"
    )
    DOWNLOAD_DIR: str = Field(default="/app/data/rfp_documents", env="DOWNLOAD_DIR")
    MAX_CONCURRENT_REQUESTS: int = Field(default=4, env="MAX_CONCURRENT_REQUESTS")
    DOWNLOAD_TIMEOUT: int = Field(default=60, env="DOWNLOAD_TIMEOUT")
    USER_AGENT: str = Field(
        default="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        env="USER_AGENT"
    )

    class Config:
        env_file = ".env"
        extra = "allow"


class AppSettings(BaseSettings):
    APP_NAME: str = Field(default="GovProcure AI Platform", env="APP_NAME")
    APP_VERSION: str = Field(default="1.0.0", env="APP_VERSION")
    DEBUG: bool = Field(default=False, env="DEBUG")
    LOG_LEVEL: str = Field(default="INFO", env="LOG_LEVEL")
    SECRET_KEY: str = Field(default="change-me-in-production", env="SECRET_KEY")
    ALGORITHM: str = Field(default="HS256", env="ALGORITHM")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, env="ACCESS_TOKEN_EXPIRE_MINUTES")

    # Company profile for relevance scoring
    COMPANY_NAME: str = Field(default="TechGov Solutions LLC", env="COMPANY_NAME")
    COMPANY_SERVICES: str = Field(
        default="Application Development,Cloud Engineering,Data Analytics,Business Process Automation,Digital Transformation",
        env="COMPANY_SERVICES"
    )
    COMPANY_CLEARANCES: str = Field(
        default="SOC 2,ISO 27001,HIPAA",
        env="COMPANY_CLEARANCES"
    )

    # CORS
    BACKEND_CORS_ORIGINS: List[str] = Field(
        default=["http://localhost:3000", "http://localhost:8000"],
        env="BACKEND_CORS_ORIGINS"
    )

    # Pagination
    DEFAULT_PAGE_SIZE: int = Field(default=20, env="DEFAULT_PAGE_SIZE")
    MAX_PAGE_SIZE: int = Field(default=100, env="MAX_PAGE_SIZE")

    @property
    def company_services_list(self) -> List[str]:
        return [s.strip() for s in self.COMPANY_SERVICES.split(",")]

    @property
    def company_clearances_list(self) -> List[str]:
        return [c.strip() for c in self.COMPANY_CLEARANCES.split(",")]

    class Config:
        env_file = ".env"
        extra = "allow"


class Settings(
    AppSettings,
    DatabaseSettings,
    RedisSettings,
    ElasticsearchSettings,
    ChromaDBSettings,
    OllamaSettings,
    CelerySettings,
    CrawlerSettings,
):
    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
