"""Configuration defaults for the tiny sample app."""

import os

APP_NAME = "tiny-notes"
MAX_RETRIES = 3
RATE_LIMIT_PER_MIN = 60


def load_config() -> dict[str, object]:
    """Read runtime settings from environment variables with safe defaults."""
    return {
        "app_name": os.getenv("APP_NAME", APP_NAME),
        "max_retries": int(os.getenv("MAX_RETRIES", str(MAX_RETRIES))),
        "rate_limit_per_min": int(
            os.getenv("RATE_LIMIT_PER_MIN", str(RATE_LIMIT_PER_MIN))
        ),
        "debug": os.getenv("DEBUG", "false").lower() == "true",
    }
