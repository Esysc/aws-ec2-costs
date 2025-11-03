"""AWS API client with retry logic and caching."""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from config import AnalyzerConfig

logger = logging.getLogger(__name__)


class AWSClient:
    """AWS API client with caching and retry logic."""

    def __init__(self, config: AnalyzerConfig):
        """Initialize AWS client with configuration.

        Args:
            config: Analyzer configuration containing AWS settings.
        """
        self.config = config
        self.cache_dir = Path(".cache/ec2_analyzer")
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        # Configure boto3 connection pooling to prevent "connection pool is full" warnings
        # This increases the max concurrent connections and connection pool size
        boto3_config = Config(
            max_pool_connections=20,  # Increase connection pool size
            retries={"max_attempts": config.retry_count, "mode": "adaptive"},
        )

        # Initialize boto3 clients with optimized connection pooling
        session = boto3.Session(profile_name=config.aws_profile)
        self.ec2 = session.client(
            "ec2", region_name=config.aws_region, config=boto3_config
        )
        self.pricing = session.client(
            "pricing", region_name=config.aws_pricing_region, config=boto3_config
        )
        self.ce = session.client(
            "ce", region_name="us-east-1", config=boto3_config
        )  # Cost Explorer is only in us-east-1

    def _get_cache_file(self, category: str, identifier: str) -> Path:
        """Get cache file path with region/profile specificity."""
        category_dir = self.cache_dir / category
        category_dir.mkdir(parents=True, exist_ok=True)

        # Sanitize identifier for filename (replace special chars)
        safe_name = identifier.replace("/", "_").replace(":", "_")

        # Add region suffix for pricing data (prices vary by region)
        if category == "pricing" or identifier == "all_pricing":
            safe_name = f"{safe_name}_{self.config.aws_region}"

        # Add profile suffix for infrastructure data (instances, specs, RI vary by account/profile)
        elif category in ["cache", "specs"] and identifier in [
            "instances",
            "reserved_instances",
        ]:
            safe_name = f"{safe_name}_{self.config.aws_profile}"

        return category_dir / f"{safe_name}.json"

    def _is_cache_valid(self, cache_file: Path) -> bool:
        """Check if cache is still valid based on file age."""
        if not cache_file.exists():
            return False

        try:
            # Cache is valid for 1 hour
            cache_age = datetime.now() - datetime.fromtimestamp(
                cache_file.stat().st_mtime
            )
            return cache_age < timedelta(hours=1)
        except Exception as e:
            logger.debug(f"Error checking cache validity for {cache_file}: {e}")
            return False

    def _read_cache(self, cache_file: Path) -> Optional[Any]:
        """Read cached data."""
        if not cache_file.exists():
            return None
        try:
            with open(cache_file) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read cache {cache_file}: {e}")
            return None

    def _write_cache(self, cache_file: Path, data: Any) -> None:
        """Write data to cache."""
        try:
            with open(cache_file, "w") as f:
                json.dump(data, f)
        except Exception as e:
            logger.warning(f"Failed to write cache {cache_file}: {e}")

    def _retry_operation(
        self, operation, *args, suppress_errors=False, **kwargs
    ) -> Optional[Any]:
        """Retry operation with exponential backoff.

        Args:
            operation: The function to retry.
            suppress_errors: If True, only log at debug level (for expected
                           errors like invalid instance types).
        """
        delay = self.config.retry_delay

        for attempt in range(1, self.config.retry_count + 1):
            try:
                return operation(*args, **kwargs)
            except (ClientError, BotoCoreError) as e:
                if attempt < self.config.retry_count:
                    logger.debug(
                        f"Attempt {attempt}/{self.config.retry_count} failed "
                        f"(retrying in {delay}s): {e}"
                    )
                    time.sleep(delay)
                    delay *= 2
                else:
                    if suppress_errors:
                        logger.debug(
                            f"All {self.config.retry_count} attempts failed (expected): {e}"
                        )
                    else:
                        logger.error(
                            f"All {self.config.retry_count} attempts failed: {e}"
                        )
                    return None
        return None

    def _extract_instance_name(self, instance: Dict[str, Any]) -> str:
        """Extract instance name from tags."""
        if instance.get("Tags"):
            for tag in instance["Tags"]:
                if tag["Key"] == "Name":
                    return tag["Value"]
        return "NoName"

    def get_instances(self) -> List[Dict[str, Any]]:
        """Fetch all instances with their details - always fetch fresh infrastructure data."""
        logger.info("Fetching instance details...")

        # Always fetch fresh infrastructure data (don't use cache for instances)

        instances = []
        try:
            paginator = self.ec2.get_paginator("describe_instances")

            for page in paginator.paginate(
                Filters=[
                    {"Name": "instance-state-name", "Values": ["running", "stopped"]}
                ]
            ):
                for reservation in page.get("Reservations", []):
                    for instance in reservation.get("Instances", []):
                        instances.append(
                            {
                                "name": self._extract_instance_name(instance),
                                "instance_id": instance["InstanceId"],
                                "instance_type": instance["InstanceType"],
                                "state": instance["State"]["Name"],
                                "tags": instance.get("Tags", []),
                            }
                        )

            logger.info(f"✓ Fetched {len(instances)} instances")
            return instances

        except Exception as e:
            logger.error(f"Failed to fetch instances from AWS: {e}")
            return []

    def get_reserved_instances(self) -> Dict[str, List[Dict[str, Any]]]:
        """Fetch all active Reserved Instances and map by instance type - always fetch fresh infrastructure data.

        Returns a dict mapping instance_type -> list of RI details
        """
        logger.info("Fetching Reserved Instances...")

        # Always fetch fresh infrastructure data (don't use cache for Reserved Instances)

        reserved_instances: Dict[str, List[Dict[str, Any]]] = {}

        try:
            # Note: describe_reserved_instances doesn't support pagination, so we call it directly
            response = self.ec2.describe_reserved_instances(
                Filters=[{"Name": "state", "Values": ["active"]}]
            )

            for ri in response.get("ReservedInstances", []):
                itype = ri["InstanceType"]

                if itype not in reserved_instances:
                    reserved_instances[itype] = []

                reserved_instances[itype].append(
                    {
                        "reservation_id": ri["ReservedInstancesId"],
                        "instance_type": ri["InstanceType"],
                        "offering_type": ri[
                            "OfferingType"
                        ],  # All_Upfront, Partial_Upfront, No_Upfront
                        "tenancy": ri.get("Tenancy", "default"),
                        "scope": ri.get(
                            "Scope", "Region"
                        ),  # Region or Availability Zone
                        "availability_zone": ri.get("AvailabilityZone"),
                        "instance_count": ri["InstanceCount"],
                        "state": ri["State"],
                    }
                )

            logger.info(
                f"✓ Fetched Reserved Instances covering {len(reserved_instances)} instance types"
            )
            return reserved_instances

        except Exception as e:
            logger.warning(f"Failed to fetch Reserved Instances: {e}")
            return {}

    def get_instance_specs_batch(
        self, instance_types: List[str]
    ) -> Dict[str, Dict[str, Any]]:
        """Fetch specs for multiple instance types efficiently, with fallback to stale cache."""
        if not instance_types:
            return {}

        logger.info(f"Fetching specs for {len(instance_types)} instance types...")

        specs = {}

        # AWS API can accept multiple instance types at once
        for itype in instance_types:
            cache_file = self._get_cache_file("specs", itype)

            # Try cache first (valid or stale)
            if cache_file.exists():
                cached_data = self._read_cache(cache_file)
                if cached_data:
                    if self._is_cache_valid(cache_file):
                        logger.debug(f"✓ Using fresh cached specs for {itype}")
                    else:
                        logger.debug(f"⚠ Using stale cached specs for {itype}")
                    specs[itype] = cached_data
                    continue

            # Fetch from AWS
            result = self._retry_operation(
                self.ec2.describe_instance_types, InstanceTypes=[itype]
            )

            if result and result.get("InstanceTypes"):
                instance_info = result["InstanceTypes"][0]
                spec_data = {
                    "vcpus": instance_info.get("VCpuInfo", {}).get("DefaultVCpus"),
                    "memory_mib": instance_info.get("MemoryInfo", {}).get("SizeInMiB"),
                    "network_performance": instance_info.get("NetworkInfo", {}).get(
                        "NetworkPerformance"
                    ),
                    "processor_manufacturer": instance_info.get(
                        "ProcessorInfo", {}
                    ).get("Manufacturer"),
                }
                specs[itype] = spec_data
                self._write_cache(cache_file, spec_data)
                logger.debug(f"Fetched specs for {itype}")
            else:
                # AWS API failed, try to use stale cache as fallback
                if cache_file.exists():
                    cached_data = self._read_cache(cache_file)
                    if cached_data:
                        logger.debug(
                            f"⚠ Using stale cached specs as fallback for {itype}"
                        )
                        specs[itype] = cached_data
                    else:
                        specs[itype] = {
                            "vcpus": None,
                            "memory_mib": None,
                            "network_performance": None,
                            "processor_manufacturer": "Unknown",
                        }
                else:
                    specs[itype] = {
                        "vcpus": None,
                        "memory_mib": None,
                        "network_performance": None,
                        "processor_manufacturer": "Unknown",
                    }

        return specs

    def get_pricing_batch(
        self, instance_types: List[str]
    ) -> Dict[str, Optional[float]]:
        """Fetch pricing for multiple instance types concurrently."""
        logger.info(f"Fetching pricing for {len(instance_types)} instance types...")

        # Try to load existing pricing cache
        pricing_cache_file = self._get_cache_file("cache", "all_pricing")
        cached_pricing = {}
        if self._is_cache_valid(pricing_cache_file):
            cached_data = self._read_cache(pricing_cache_file)
            if cached_data:
                cached_pricing = cached_data
                logger.debug(
                    f"Loaded cached pricing for {len(cached_pricing)} instance types"
                )

        pricing = {}
        types_to_fetch = []

        # Check which instance types we already have cached
        for itype in instance_types:
            if itype in cached_pricing:
                pricing[itype] = cached_pricing[itype]
                logger.debug(
                    f"Using cached price for {itype}: ${cached_pricing[itype]:.4f}/hr"
                    if cached_pricing[itype]
                    else f"Using cached price for {itype}: None"
                )
            else:
                types_to_fetch.append(itype)

        # Fetch missing pricing data
        if types_to_fetch:
            logger.debug(
                f"Fetching pricing for {len(types_to_fetch)} new instance types..."
            )
            with ThreadPoolExecutor(max_workers=self.config.max_workers) as executor:
                futures = {
                    executor.submit(self._get_price_for_type_no_cache, itype): itype
                    for itype in types_to_fetch
                }

                for future in as_completed(futures):
                    itype = futures[future]
                    try:
                        price = future.result()
                        pricing[itype] = price
                        if price is not None:
                            logger.debug(f"Price for {itype}: ${price:.4f}/hr")
                    except Exception as e:
                        logger.error(f"Failed to get price for {itype}: {e}")
                        pricing[itype] = None

            # Update the consolidated cache with all pricing data
            all_pricing = {
                **cached_pricing,
                **{itype: pricing[itype] for itype in types_to_fetch},
            }
            self._write_cache(pricing_cache_file, all_pricing)

        return pricing

    def _parse_pricing_response(
        self, result: Dict[str, Any], instance_type: str
    ) -> Optional[float]:
        """Parse AWS Pricing API response to extract hourly price.

        Returns:
            Hourly price in USD, or None if unavailable
        """
        if not result or not result.get("PriceList"):
            logger.warning(
                f"No pricing data returned from AWS for {instance_type} in {self.config.aws_region} - check region or instance type validity"
            )
            return None

        try:
            price_data = json.loads(result["PriceList"][0])
            on_demand = price_data.get("terms", {}).get("OnDemand", {})

            if not on_demand:
                logger.warning(
                    f"No OnDemand pricing found for {instance_type} - instance type may not exist in this region"
                )
                return None

            first_term = next(iter(on_demand.values()))
            price_dimensions = first_term.get("priceDimensions", {})

            if not price_dimensions:
                return None

            first_dimension = next(iter(price_dimensions.values()))
            price_str = first_dimension.get("pricePerUnit", {}).get("USD", "0")
            price = float(price_str)

            # Warn if price is 0 (likely API issue)
            if price == 0:
                logger.warning(
                    f"Pricing API returned $0 for {instance_type} in {self.config.aws_region} - this may indicate missing pricing data"
                )

            return price

        except Exception as e:
            logger.warning(f"Failed to parse price for {instance_type}: {e}")
            return None

    def _get_price_for_type(self, instance_type: str) -> Optional[float]:
        """Get price for a single instance type with individual caching (legacy method)."""
        cache_file = self._get_cache_file("pricing", instance_type)

        # Try cache first
        if self._is_cache_valid(cache_file):
            cached_price = self._read_cache(cache_file)
            if cached_price is not None:
                return cached_price

        price = self._get_price_for_type_no_cache(instance_type)

        # Cache the result even if None
        self._write_cache(cache_file, price)
        return price

    def _get_price_for_type_no_cache(self, instance_type: str) -> Optional[float]:
        """Get price for a single instance type without caching."""
        # Fetch from AWS Pricing API
        region_name = self.config.get_region_display_name(self.config.aws_region)

        result = self._retry_operation(
            self.pricing.get_products,
            ServiceCode="AmazonEC2",
            Filters=[
                {"Type": "TERM_MATCH", "Field": "instanceType", "Value": instance_type},
                {"Type": "TERM_MATCH", "Field": "location", "Value": region_name},
                {"Type": "TERM_MATCH", "Field": "tenancy", "Value": "shared"},
                {"Type": "TERM_MATCH", "Field": "operatingSystem", "Value": "Linux"},
                {"Type": "TERM_MATCH", "Field": "preInstalledSw", "Value": "NA"},
                {"Type": "TERM_MATCH", "Field": "capacitystatus", "Value": "Used"},
                {"Type": "TERM_MATCH", "Field": "currentGeneration", "Value": "Yes"},
            ],
            MaxResults=1,
        )

        if result:
            return self._parse_pricing_response(result, instance_type)

        return None

    def _find_equivalent(
        self,
        instance_type: str,
        specs: Dict[str, Any],
        vendor_type: str,
        vendor_checks: list[str],
        candidate_fn,
    ) -> Optional[str]:
        """Generic method to find CPU vendor equivalent.

        Args:
            instance_type: Current instance type
            specs: Instance specifications
            vendor_type: Type name for logging (e.g., "AMD", "ARM")
            vendor_checks: List of strings to check in manufacturer name
            candidate_fn: Function that returns candidate type name or None

        Returns:
            Equivalent instance type or None
        """
        # Check if already this vendor
        manufacturer = specs.get("processor_manufacturer", "").lower()
        if any(check in manufacturer for check in vendor_checks):
            return None  # Already this vendor

        # Get candidate equivalent type
        candidate = candidate_fn(instance_type)
        if not candidate:
            return None

        # Check if candidate exists in region
        result = self._retry_operation(
            self.ec2.describe_instance_types,
            InstanceTypes=[candidate],
            suppress_errors=True,
        )

        if result and result.get("InstanceTypes"):
            candidate_instance = result["InstanceTypes"][0]

            # Verify specs match
            current_vcpus = specs.get("vcpus")
            current_memory = specs.get("memory_mib")

            candidate_vcpus = candidate_instance.get("VCpuInfo", {}).get("DefaultVCpus")
            candidate_memory = candidate_instance.get("MemoryInfo", {}).get("SizeInMiB")

            if current_vcpus == candidate_vcpus and current_memory == candidate_memory:
                logger.debug(
                    f"Valid {vendor_type} equivalent found: {instance_type} → {candidate}"
                )
                return candidate
            else:
                logger.debug(
                    f"{vendor_type} equivalent {candidate} has different specs (not equivalent)"
                )

        return None

    def find_amd_equivalent(
        self, instance_type: str, specs: Dict[str, Any]
    ) -> Optional[str]:
        """Find AMD equivalent for Intel instance type."""

        def get_amd_candidate(itype: str) -> Optional[str]:
            # Avoid double 'a' (e.g., m5a → m5aa)
            if not itype.replace("a.", ".").startswith("a"):
                parts = itype.split(".")
                return parts[0] + "a." + parts[1]
            return None

        return self._find_equivalent(
            instance_type, specs, "AMD", ["amd"], get_amd_candidate
        )

    def _find_closest_alternative(
        self,
        instance_type: str,
        specs: Dict[str, Any],
        current_price: float,
        vendor_type: str,
        vendor_checks: list[str],
    ) -> Optional[tuple[str, str, float]]:
        """Generic method to find closest CPU vendor alternative.

        Args:
            instance_type: Current instance type
            specs: Instance specifications
            current_price: Current hourly price
            vendor_type: Type name for logging (e.g., "AMD", "ARM")
            vendor_checks: List of strings to check in manufacturer name

        Returns:
            Tuple of (instance_type, reasoning, price) or None
        """
        # Skip if already this vendor
        manufacturer = specs.get("processor_manufacturer", "").lower()
        if any(check in manufacturer for check in vendor_checks):
            return None

        target_vcpus = specs.get("vcpus")
        target_memory = specs.get("memory_mib")

        if not target_vcpus or not target_memory:
            return None

        try:
            # Fetch all instance types in region
            paginator = self.ec2.get_paginator("describe_instance_types")
            all_instances = []

            for page in paginator.paginate():
                all_instances.extend(page.get("InstanceTypes", []))

            # Filter for this vendor's instances with compatible specs
            candidates = self._filter_vendor_candidates(
                all_instances, vendor_checks, target_vcpus, target_memory
            )

            if not candidates:
                return None

            # Sort by score (closest match first)
            sorted_candidates = sorted(candidates, key=lambda x: x["score"])

            # Find cheapest alternative
            return self._find_cheapest_alternative(
                sorted_candidates,
                current_price,
                instance_type,
                target_vcpus,
                target_memory,
                vendor_type,
            )

        except Exception as e:
            logger.debug(
                f"Error finding closest {vendor_type} alternative for {instance_type}: {e}"
            )
            return None

    def find_closest_amd_alternative(
        self, instance_type: str, specs: Dict[str, Any], current_price: float
    ) -> Optional[tuple[str, str, float]]:
        """Find closest AMD alternative when no direct equivalent exists."""
        return self._find_closest_alternative(
            instance_type, specs, current_price, "AMD", ["amd"]
        )

    def find_arm_equivalent(
        self, instance_type: str, specs: Dict[str, Any]
    ) -> Optional[str]:
        """Find ARM (Graviton) equivalent for instance type."""
        # Map common instance families to their ARM equivalents
        family_mapping = {
            "t2": "t4g",
            "t3": "t4g",
            "t3a": "t4g",
            "m4": "m7g",
            "m5": "m6g",
            "m5a": "m6g",
            "m5zn": "m6g",
            "c5": "c6g",
            "c5a": "c6g",
            "c5zn": "c6g",
            "r5": "r6g",
            "r5a": "r6g",
            "r5zn": "r6g",
            "i3": "i4g",
            "i3en": "i4g",
        }

        def get_arm_candidate(itype: str) -> Optional[str]:
            family = itype.split(".")[0]
            arm_family = family_mapping.get(family)
            if not arm_family:
                logger.debug(f"No ARM family mapping available for {family}")
                return None
            # e.g., "t3.large" → "t4g.large"
            return itype.replace(family + ".", arm_family + ".", 1)

        return self._find_equivalent(
            instance_type, specs, "ARM", ["arm", "graviton"], get_arm_candidate
        )

    def find_closest_arm_alternative(
        self, instance_type: str, specs: Dict[str, Any], current_price: float
    ) -> Optional[tuple[str, str, float]]:
        """Find closest ARM (Graviton) alternative when no direct equivalent exists."""
        return self._find_closest_alternative(
            instance_type, specs, current_price, "ARM", ["arm", "graviton"]
        )

    def _filter_vendor_candidates(
        self,
        all_instances: List[Dict[str, Any]],
        vendor_checks: list[str],
        target_vcpus: int,
        target_memory: int,
    ) -> List[Dict[str, Any]]:
        """Filter instance types to find vendor-specific candidates with compatible specs.

        Returns:
            List of candidate dicts with type, vcpus, memory, and score
        """
        candidates = []
        for inst in all_instances:
            # Check if correct vendor
            processor = inst.get("ProcessorInfo", {}).get("Manufacturer", "").lower()
            if not any(check in processor for check in vendor_checks):
                continue

            # Check vCPUs and memory (allow ±1 vCPU, ±15% memory)
            vcpus = inst.get("VCpuInfo", {}).get("DefaultVCpus", 0)
            memory = inst.get("MemoryInfo", {}).get("SizeInMiB", 0)

            vcpu_diff = abs(vcpus - target_vcpus)
            memory_diff_percent = (
                abs(memory - target_memory) / target_memory * 100
                if target_memory
                else 0
            )

            if vcpu_diff <= 1 and memory_diff_percent <= 15:
                instance_name = inst.get("InstanceType", "")
                candidates.append(
                    {
                        "type": instance_name,
                        "vcpus": vcpus,
                        "memory": memory,
                        "vcpu_diff": vcpu_diff,
                        "memory_diff": memory_diff_percent,
                        "score": vcpu_diff
                        + (memory_diff_percent / 100),  # Lower is better
                    }
                )

        return candidates

    def _find_cheapest_alternative(
        self,
        sorted_candidates: List[Dict[str, Any]],
        current_price: float,
        instance_type: str,
        target_vcpus: int,
        target_memory: int,
        vendor_type: str,
    ) -> Optional[tuple[str, str, float]]:
        """Find the cheapest alternative from sorted candidates.

        Returns:
            Tuple of (instance_type, reasoning, price) or None
        """
        # Get pricing for candidates
        candidate_types = [c["type"] for c in sorted_candidates]
        candidate_pricing = self.get_pricing_batch(candidate_types)

        # Filter to only cheaper options (with valid pricing)
        cheaper_options = []
        for candidate in sorted_candidates:
            price = candidate_pricing.get(candidate["type"])
            # Validate price: must exist, be > 0, and be cheaper than current
            if price is not None and price > 0 and price < current_price:
                cheaper_options.append(
                    {**candidate, "price": price, "savings": current_price - price}
                )
            elif price is None or price <= 0:
                logger.debug(
                    f"Skipping {vendor_type} alternative {candidate['type']} - pricing unavailable or invalid"
                )

        if not cheaper_options:
            logger.debug(
                f"No cheaper {vendor_type} alternatives found for {instance_type} (closest would be more expensive)"
            )
            return None

        # Return the cheapest option (best value)
        best = min(cheaper_options, key=lambda x: x["price"])

        reasoning = f"Alternative match: {best['vcpus']} vCPU, {best['memory']} MB (vs target {target_vcpus} vCPU, {target_memory} MB)"
        logger.debug(
            f"Found cheaper {vendor_type} alternative: {instance_type} → {best['type']} (saves ${best['savings']:.4f}/hr)"
        )
        return (best["type"], reasoning, best["price"])
