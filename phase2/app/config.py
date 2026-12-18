"""Runtime settings, read from environment variables.

Business numbers (fees, limits, timeouts) are NOT here. They live in
config/business_rules.json and can be changed at runtime by an admin.
This file only holds "where is what" settings: database URL, biller URLs, keys.
"""

import os


class Settings:
    def __init__(self) -> None:
        self.database_url = os.getenv("DATABASE_URL", "sqlite:///./paylink.db")
        self.db_pool_size = int(os.getenv("DB_POOL_SIZE", "8"))
        # "memory" = events handled inside the API process (tests, local run)
        # "redis"  = events go through Redis and are handled by the worker process
        self.event_bus = os.getenv("EVENT_BUS", "memory")
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.billers_base_url = os.getenv("BILLERS_BASE_URL", "http://localhost:9000")
        self.sms_provider_url = os.getenv("SMS_PROVIDER_URL", "http://localhost:9000/sms")
        self.public_base_url = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000")
        self.electroco_api_version = os.getenv("ELECTROCO_API_VERSION", "v1")
        self.electroco_secret = os.getenv("ELECTROCO_SECRET", "electroco-dev-secret")
        self.topupnet_callback_token = os.getenv("TOPUPNET_CALLBACK_TOKEN", "topupnet-dev-token")
        # Development keys only. Set real values through environment variables.
        self.admin_api_key = os.getenv("ADMIN_API_KEY", "admin-dev-key")
        self.support_api_key = os.getenv("SUPPORT_API_KEY", "support-dev-key")


settings = Settings()
