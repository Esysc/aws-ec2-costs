"""Configuration management for EC2 cost analyzer."""

import os
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv

load_dotenv()


@dataclass
class AnalyzerConfig:
    """Configuration for EC2 analyzer.

    Can be configured via:
    - Environment variables (e.g., AWS_REGION, AWS_PROFILE)
    - .env file in current directory
    - Direct instantiation with parameters
    """

    # AWS Settings
    aws_region: str = os.getenv("AWS_REGION", "eu-west-1")
    aws_profile: Optional[str] = os.getenv("AWS_PROFILE", None)
    # AWS Pricing API is a global service only available in us-east-1, regardless of instance region
    # Pricing data queried from us-east-1 applies to all regions (region-specific pricing handled in queries)
    aws_pricing_region: str = "us-east-1"

    # Thresholds (configurable via environment variables)
    # For "high savings" indicator - any savings >= this monthly amount
    significant_savings_threshold_monthly: float = float(
        os.getenv("SAVINGS_THRESHOLD_MONTHLY", "50")
    )
    # For "high savings" indicator - any savings >= this percent
    significant_savings_threshold_percent: float = float(
        os.getenv("SAVINGS_THRESHOLD_PERCENT", "10")
    )
    # For "moderate savings" indicator - any savings > this monthly amount
    moderate_savings_threshold_monthly: float = float(
        os.getenv("MODERATE_SAVINGS_THRESHOLD_MONTHLY", "10")
    )

    # Retry configuration (configurable via environment variables)
    retry_count: int = int(os.getenv("RETRY_COUNT", "3"))
    retry_delay: int = int(os.getenv("RETRY_DELAY", "2"))

    # Performance (configurable via environment variables)
    max_workers: int = int(os.getenv("MAX_WORKERS", "5"))  # Concurrent API calls
    cache_ttl_hours: int = int(os.getenv("CACHE_TTL_HOURS", "24"))  # Cache duration

    # Output
    output_file: str = os.getenv("OUTPUT_FILE", "ec2_cost_report.html")

    # Region to Display Name mapping
    region_names: dict = field(
        default_factory=lambda: {
            "us-east-1": "US East (N. Virginia)",
            "us-east-2": "US East (Ohio)",
            "us-west-1": "US West (N. California)",
            "us-west-2": "US West (Oregon)",
            "eu-west-1": "EU (Ireland)",
            "eu-west-2": "EU (London)",
            "eu-west-3": "EU (Paris)",
            "eu-central-1": "EU (Frankfurt)",
            "eu-north-1": "EU (Stockholm)",
            "ap-southeast-1": "Asia Pacific (Singapore)",
            "ap-northeast-1": "Asia Pacific (Tokyo)",
        }
    )

    def get_region_display_name(self, region_code: str) -> str:
        """Get display name for region code."""
        return self.region_names.get(region_code, "EU (Ireland)")
