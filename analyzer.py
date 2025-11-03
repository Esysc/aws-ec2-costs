"""EC2 cost analysis engine."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from aws_client import AWSClient
from config import AnalyzerConfig

logger = logging.getLogger(__name__)


@dataclass
class InstanceAnalysis:
    """Analysis results for a single instance."""

    name: str
    instance_id: str
    instance_type: str
    state: str
    tags: List[Dict[str, str]]
    cpu_vendor: str
    current_price: float
    amd_equivalent: Optional[str]
    amd_price: Optional[float]
    monthly_savings: float = 0.0
    percent_savings: float = 0.0
    amd_alternative: Optional[str] = None  # Closest match if no direct equivalent
    alternative_price: Optional[float] = None  # Price of alternative
    alternative_reasoning: Optional[str] = None  # Why this alternative was chosen
    alternative_savings: float = 0.0  # Potential savings with alternative
    arm_equivalent: Optional[str] = None  # Direct ARM (Graviton) equivalent
    arm_price: Optional[float] = None  # Price of ARM equivalent
    arm_alternative: Optional[str] = None  # Closest ARM match if no direct equivalent
    arm_alternative_price: Optional[float] = None  # Price of ARM alternative
    arm_alternative_reasoning: Optional[
        str
    ] = None  # Why this ARM alternative was chosen
    arm_savings: float = 0.0  # Potential savings with ARM (direct or alternative)
    has_reserved_instance: bool = False  # Whether instance is covered by an RI
    reserved_instance_type: Optional[
        str
    ] = None  # Type of RI (All_Upfront, Partial_Upfront, No_Upfront)
    reserved_instance_tenancy: Optional[
        str
    ] = None  # RI tenancy (default, dedicated, host)
    ri_amd_savings: float = (
        0.0  # Additional potential savings if RI instance switched to AMD
    )

    @property
    def is_amd(self) -> bool:
        """Check if instance is AMD-based."""
        return "amd" in self.cpu_vendor.lower()

    @property
    def is_arm(self) -> bool:
        """Check if instance is ARM-based (Graviton)."""
        return "arm" in self.cpu_vendor.lower() or "graviton" in self.cpu_vendor.lower()

    @property
    def is_running(self) -> bool:
        """Check if instance is running."""
        return self.state == "running"

    @property
    def is_stopped(self) -> bool:
        """Check if instance is stopped (incurs no cost while stopped)."""
        return self.state == "stopped"

    @property
    def has_cost_impact(self) -> bool:
        """Check if instance incurs costs (running instances only)."""
        return self.is_running

    @property
    def can_switch_to_amd(self) -> bool:
        """Check if can switch to AMD."""
        return (
            self.amd_equivalent is not None
            and not self.is_amd
            and self.amd_price is not None
            and self.current_price > 0
        )

    @property
    def savings_class(self) -> str:
        """Get CSS class based on savings amount.

        Returns:
            - "already-amd": Already using AMD (optimized)
            - "high-savings": Significant savings opportunity (>=$50/mo or >=10%)
            - "moderate-savings": Moderate savings (>$10/mo)
            - "no-savings": No AMD equivalent available
            - "": Minor or no savings
        """
        # Already AMD instances - mark as optimized (blue)
        if self.is_amd:
            return "already-amd"

        # Intel instances that can't switch to AMD - mark as no savings available (red)
        if not self.can_switch_to_amd:
            return "no-savings"

        if self.monthly_savings >= 50 or self.percent_savings >= 10:
            return "high-savings"
        elif self.monthly_savings > 10:
            return "moderate-savings"
        return ""


class CostAnalyzer:
    """Analyzes EC2 instances and computes cost optimization metrics."""

    def __init__(self, config: AnalyzerConfig):
        """Initialize cost analyzer with configuration.

        Args:
            config: Analyzer configuration.
        """
        self.config = config
        self.aws = AWSClient(config)
        self.total_ec2_cost: Optional[
            Dict[str, float]
        ] = None  # Contains unblended, amortized, discount, discount_percent

    def _find_equivalents_and_alternatives(
        self,
        instance_types: set,
        specs: Dict[str, Dict[str, Any]],
        pricing: Dict[str, Optional[float]],
        vendor_name: str,
        find_equivalent_fn,
        find_alternative_fn,
        vendor_checks: list[str],
        exclude_checks: Optional[list[str]] = None,
    ) -> tuple[Dict[str, str], Dict[str, Dict[str, Any]]]:
        """Generic method to find equivalents and alternatives for a CPU vendor.

        Returns:
            Tuple of (equivalents_dict, alternatives_dict)
        """
        exclude_checks = exclude_checks or []

        # Find direct equivalents in parallel
        equivalents = {}
        with ThreadPoolExecutor(max_workers=self.config.max_workers) as executor:
            futures = {
                executor.submit(find_equivalent_fn, itype, specs.get(itype, {})): itype
                for itype in instance_types
            }

            for future in futures:
                itype = futures[future]
                try:
                    equiv = future.result()
                    if equiv:
                        equivalents[itype] = equiv
                except Exception as e:
                    logger.debug(
                        f"Failed to find {vendor_name} equivalent for {itype}: {e}"
                    )

        # Get pricing for equivalents
        types_to_price = [
            equiv for equiv in equivalents.values() if equiv not in pricing
        ]
        if types_to_price:
            new_pricing = self.aws.get_pricing_batch(types_to_price)
            pricing.update(new_pricing)

        # Find closest alternatives for instances without direct equivalents
        alternatives = {}
        with ThreadPoolExecutor(max_workers=self.config.max_workers) as executor:
            futures = {}
            for itype in instance_types:
                spec = specs.get(itype, {})
                cpu_vendor = spec.get("processor_manufacturer", "").lower()
                current_price = pricing.get(itype, 0) or 0

                # Check if we should look for alternative
                has_direct_equiv = itype in equivalents
                is_target_vendor = any(check in cpu_vendor for check in vendor_checks)
                is_excluded_vendor = any(
                    check in cpu_vendor for check in exclude_checks
                )

                if (
                    not has_direct_equiv
                    and not is_target_vendor
                    and not is_excluded_vendor
                    and current_price > 0
                ):
                    futures[
                        executor.submit(find_alternative_fn, itype, spec, current_price)
                    ] = itype

            for future in futures:
                itype = futures[future]
                try:
                    result = future.result()
                    if result:
                        alt_type, reasoning, alt_price = result
                        alternatives[itype] = {
                            "type": alt_type,
                            "reasoning": reasoning,
                            "price": alt_price,
                        }
                except Exception as e:
                    logger.debug(
                        f"Failed to find {vendor_name} alternative for {itype}: {e}"
                    )

        return equivalents, alternatives

    def _process_vendor_equivalent(
        self,
        itype: str,
        current_price: float,
        equivalents: Dict[str, str],
        alternatives: Dict[str, Dict[str, Any]],
        pricing: Dict[str, Optional[float]],
        vendor_name: str,
    ) -> tuple[
        Optional[str],
        Optional[float],
        float,
        Optional[str],
        Optional[float],
        Optional[str],
        float,
    ]:
        """Process vendor equivalent and alternative, calculating savings.

        Returns:
            Tuple of (equiv_type, equiv_price, savings, alt_type, alt_price,
                     alt_reasoning, alt_savings)
        """
        equiv_type = equivalents.get(itype)
        equiv_price = pricing.get(equiv_type) if equiv_type else None
        savings = 0.0

        # Calculate savings for direct equivalent
        if (
            equiv_type
            and equiv_price is not None
            and equiv_price > 0
            and current_price > 0
        ):
            hourly_savings = current_price - equiv_price
            if hourly_savings > 0:
                savings = hourly_savings * 730  # hours per month
            else:
                logger.debug(
                    f"{vendor_name} equivalent {equiv_type} is not cheaper than {itype}"
                )
        elif equiv_type and (equiv_price is None or equiv_price <= 0):
            logger.warning(
                f"{vendor_name} equivalent {equiv_type} pricing unavailable for {itype}"
            )

        # Check for alternative if no direct equivalent
        alt_type = None
        alt_price = None
        alt_reasoning = None
        alt_savings = 0.0

        alt_info = alternatives.get(itype)
        if alt_info and not equiv_type:
            alt_type = alt_info["type"]
            alt_price = alt_info["price"]
            alt_reasoning = alt_info["reasoning"]

            if alt_price is not None and alt_price > 0 and current_price > 0:
                alt_hourly_savings = current_price - alt_price
                if alt_hourly_savings > 0:
                    alt_savings = alt_hourly_savings * 730
                else:
                    logger.debug(
                        f"{vendor_name} alternative {alt_type} is not cheaper "
                        f"than {itype}"
                    )
            elif alt_price is None or alt_price <= 0:
                logger.warning(
                    f"{vendor_name} alternative pricing for {alt_type} unavailable"
                )

        return (
            equiv_type,
            equiv_price,
            savings,
            alt_type,
            alt_price,
            alt_reasoning,
            alt_savings,
        )

    def _build_instance_analysis(
        self,
        instance: Dict[str, Any],
        spec: Dict[str, Any],
        current_price: float,
        amd_data: tuple,
        arm_data: tuple,
    ) -> InstanceAnalysis:
        """Build InstanceAnalysis object from processed data.

        Args:
            instance: Instance metadata
            spec: Instance specifications
            current_price: Current hourly price
            amd_data: Tuple from _process_vendor_equivalent for AMD
            arm_data: Tuple from _process_vendor_equivalent for ARM
        """
        (
            amd_type,
            amd_price,
            monthly_savings,
            amd_alt_type,
            alt_price,
            alt_reasoning,
            alt_savings,
        ) = amd_data
        (
            arm_type,
            arm_price,
            arm_savings,
            arm_alt_type,
            arm_alt_price,
            arm_alt_reasoning,
            _,
        ) = arm_data

        # Calculate percent savings
        percent_savings = 0.0
        if monthly_savings > 0 and current_price > 0:
            percent_savings = ((current_price - (amd_price or 0)) / current_price) * 100

        return InstanceAnalysis(
            name=instance["name"],
            instance_id=instance["instance_id"],
            instance_type=instance["instance_type"],
            state=instance["state"],
            tags=instance["tags"],
            cpu_vendor=spec.get("processor_manufacturer", "Unknown"),
            current_price=current_price,
            amd_equivalent=amd_type,
            amd_price=amd_price if amd_price is not None and amd_price > 0 else 0,
            monthly_savings=monthly_savings,
            percent_savings=percent_savings,
            amd_alternative=amd_alt_type,
            alternative_price=(
                alt_price if alt_price is not None and alt_price > 0 else 0
            ),
            alternative_reasoning=alt_reasoning,
            alternative_savings=alt_savings,
            arm_equivalent=arm_type,
            arm_price=arm_price if arm_price is not None and arm_price > 0 else 0,
            arm_alternative=arm_alt_type,
            arm_alternative_price=(
                arm_alt_price if arm_alt_price is not None and arm_alt_price > 0 else 0
            ),
            arm_alternative_reasoning=arm_alt_reasoning,
            arm_savings=arm_savings,
        )

    def analyze_all_instances(self) -> List[InstanceAnalysis]:
        """Analyze all instances in the account."""
        logger.info("Starting EC2 cost analysis...")

        # Fetch instances and instance types
        instances = self.aws.get_instances()
        instance_types = {i["instance_type"] for i in instances}

        # Get specs and pricing for all types in one batch
        specs = self.aws.get_instance_specs_batch(list(instance_types))
        pricing = self.aws.get_pricing_batch(list(instance_types))

        # Skip Cost Explorer - use on-demand pricing only
        self.total_ec2_cost = None

        # Fetch Reserved Instances
        reserved_instances = self.aws.get_reserved_instances()

        # Find AMD equivalents and alternatives
        amd_equivalents, amd_alternatives = self._find_equivalents_and_alternatives(
            instance_types=instance_types,
            specs=specs,
            pricing=pricing,
            vendor_name="AMD",
            find_equivalent_fn=self.aws.find_amd_equivalent,
            find_alternative_fn=self.aws.find_closest_amd_alternative,
            vendor_checks=["amd"],
            exclude_checks=[],
        )

        # Find ARM equivalents and alternatives
        arm_equivalents, arm_alternatives = self._find_equivalents_and_alternatives(
            instance_types=instance_types,
            specs=specs,
            pricing=pricing,
            vendor_name="ARM",
            find_equivalent_fn=self.aws.find_arm_equivalent,
            find_alternative_fn=self.aws.find_closest_arm_alternative,
            vendor_checks=["arm", "graviton"],
            exclude_checks=[],
        )

        # Build analysis for each instance
        analyses = []
        for instance in instances:
            itype = instance["instance_type"]
            spec = specs.get(itype, {})
            current_price = pricing.get(
                itype
            )  # Don't default to 0 - keep None if unavailable
            cpu_vendor = spec.get("processor_manufacturer", "Unknown")

            # Validate current price
            if current_price is None or current_price <= 0:
                logger.debug(
                    f"Skipping pricing analysis for {itype} - "
                    f"no valid pricing data available"
                )
                current_price = 0  # Display as $0 but don't calculate savings

            amd_type = amd_equivalents.get(itype)
            amd_price = (
                pricing.get(amd_type) if amd_type else None
            )  # Don't default to 0

            # Calculate savings for direct equivalent (only if both prices are valid)
            monthly_savings = 0.0
            percent_savings = 0.0
            if (
                amd_type
                and amd_price is not None
                and amd_price > 0
                and current_price > 0
            ):
                hourly_savings = current_price - amd_price
                # Only count as savings if positive
                if hourly_savings > 0:
                    monthly_savings = hourly_savings * 730  # hours per month
                    percent_savings = (hourly_savings / current_price) * 100
                else:
                    logger.debug(
                        f"AMD equivalent {amd_type} is not cheaper than {itype}"
                    )
            elif amd_type and (amd_price is None or amd_price <= 0):
                logger.warning(
                    f"AMD equivalent {amd_type} pricing unavailable for {itype}"
                )

            # Check for alternative if no direct equivalent
            alt_info = amd_alternatives.get(itype)
            amd_alt_type = None
            alt_price = None
            alt_reasoning = None
            alt_savings = 0.0

            if alt_info and not amd_type:
                amd_alt_type = alt_info["type"]
                alt_price = alt_info[
                    "price"
                ]  # Price already fetched by find_closest_amd_alternative
                alt_reasoning = alt_info["reasoning"]

                # Only count savings if alternative price is valid and cheaper
                if alt_price is not None and alt_price > 0 and current_price > 0:
                    alt_hourly_savings = current_price - alt_price
                    if alt_hourly_savings > 0:
                        alt_savings = alt_hourly_savings * 730  # hours per month
                    else:
                        logger.debug(
                            f"Alternative {amd_alt_type} is not cheaper than {itype}"
                        )
                elif alt_price is None or alt_price <= 0:
                    logger.warning(
                        f"Alternative pricing for {amd_alt_type} unavailable"
                    )

            # Process ARM equivalents and alternatives
            arm_type = arm_equivalents.get(itype)
            arm_price = pricing.get(arm_type) if arm_type else None
            arm_savings = 0.0

            # Calculate savings for ARM direct equivalent
            if (
                arm_type
                and arm_price is not None
                and arm_price > 0
                and current_price > 0
            ):
                hourly_savings = current_price - arm_price
                if hourly_savings > 0:
                    arm_savings = hourly_savings * 730  # hours per month
                else:
                    logger.debug(
                        f"ARM equivalent {arm_type} is not cheaper than {itype}"
                    )
            elif arm_type and (arm_price is None or arm_price <= 0):
                logger.warning(
                    f"ARM equivalent {arm_type} pricing unavailable for {itype}"
                )

            # Check for ARM alternative if no direct equivalent
            arm_alt_info = arm_alternatives.get(itype)
            arm_alt_type = None
            arm_alt_price = None
            arm_alt_reasoning = None

            if arm_alt_info and not arm_type:
                arm_alt_type = arm_alt_info["type"]
                arm_alt_price = arm_alt_info[
                    "price"
                ]  # Price already fetched by find_closest_arm_alternative
                arm_alt_reasoning = arm_alt_info["reasoning"]

                # Only count savings if alternative price is valid and cheaper
                if (
                    arm_alt_price is not None
                    and arm_alt_price > 0
                    and current_price > 0
                ):
                    arm_alt_hourly_savings = current_price - arm_alt_price
                    if arm_alt_hourly_savings > 0:
                        arm_savings = arm_alt_hourly_savings * 730  # hours per month
                    else:
                        logger.debug(
                            f"ARM alternative {arm_alt_type} is not cheaper "
                            f"than {itype}"
                        )
                elif arm_alt_price is None or arm_alt_price <= 0:
                    logger.warning(
                        f"ARM alternative pricing for {arm_alt_type} unavailable"
                    )

            # Check if instance is covered by a Reserved Instance
            has_ri = itype in reserved_instances and len(reserved_instances[itype]) > 0
            ri_type = None
            ri_amd_additional_savings = 0.0

            if has_ri:
                ri_info = reserved_instances[itype][0]  # Get first RI for this type
                ri_type = ri_info["offering_type"]

                # Calculate savings if this RI instance switched to AMD RI
                # Apply the account's actual RI discount percentage to both
                # current and AMD pricing
                # Get the discount percentage from Cost Explorer data (e.g., 93.3%)
                if self.total_ec2_cost is not None:
                    discount_percent = self.total_ec2_cost.get("discount_percent", 0)
                else:
                    discount_percent = 0
                discount_multiplier = 1 - (discount_percent / 100)

                # Try direct AMD equivalent first, then alternative
                amd_option_price = (
                    amd_price if amd_type else (alt_price if amd_alt_type else None)
                )

                if (
                    amd_option_price is not None
                    and amd_option_price > 0
                    and current_price > 0
                ):
                    # Calculate hourly savings at RI level
                    # (both prices are discounted by same %)
                    hourly_on_demand_savings = current_price - amd_option_price
                    hourly_ri_savings = hourly_on_demand_savings * discount_multiplier

                    if hourly_ri_savings > 0:
                        ri_amd_additional_savings = (
                            hourly_ri_savings * 730
                        )  # hours per month
                        logger.debug(
                            f"{itype} RI AMD savings: "
                            f"${hourly_ri_savings:.4f}/hr = "
                            f"${ri_amd_additional_savings:.2f}/mo "
                            f"(discount: {discount_percent}%)"
                        )
                    else:
                        logger.debug(
                            f"{itype}: AMD option not cheaper than current RI price"
                        )

            analysis = InstanceAnalysis(
                name=instance["name"],
                instance_id=instance["instance_id"],
                instance_type=itype,
                state=instance["state"],
                tags=instance["tags"],
                cpu_vendor=cpu_vendor,
                current_price=current_price,
                amd_equivalent=amd_type,
                amd_price=amd_price if amd_price is not None and amd_price > 0 else 0,
                monthly_savings=monthly_savings,
                percent_savings=percent_savings,
                amd_alternative=amd_alt_type,
                alternative_price=(
                    alt_price if alt_price is not None and alt_price > 0 else 0
                ),
                alternative_reasoning=alt_reasoning,
                alternative_savings=alt_savings,
                arm_equivalent=arm_type,
                arm_price=arm_price if arm_price is not None and arm_price > 0 else 0,
                arm_alternative=arm_alt_type,
                arm_alternative_price=(
                    arm_alt_price
                    if arm_alt_price is not None and arm_alt_price > 0
                    else 0
                ),
                arm_alternative_reasoning=arm_alt_reasoning,
                arm_savings=arm_savings,
                has_reserved_instance=has_ri,
                reserved_instance_type=ri_type,
                ri_amd_savings=ri_amd_additional_savings,
            )
            analyses.append(analysis)

        logger.info(f"Analysis complete for {len(analyses)} instances")
        return analyses

    def calculate_summary(
        self,
        analyses: List[InstanceAnalysis],
        total_ec2_cost: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """Calculate aggregate statistics, accounting for stopped instances separately.

        Args:
            analyses: List of instance analyses
            total_ec2_cost: Total EC2 spending from Cost Explorer
                          (optional, for last 30 days) Contains 'unblended'
                          (actual spend), 'amortized' (on-demand equivalent),
                          'discount', and 'discount_percent'
        """
        # Separate running and stopped instances
        running_instances = [a for a in analyses if a.is_running]
        stopped_instances = [a for a in analyses if a.is_stopped]

        # AMD/Intel counts (for running instances only - only they incur costs)
        running_amd = [a for a in running_instances if a.is_amd]
        running_intel = [a for a in running_instances if not a.is_amd]

        # Switchable instances (only from running Intel instances)
        switchable_instances = [a for a in running_instances if a.can_switch_to_amd]

        # Reserved Instance metrics
        ri_instances = [a for a in analyses if a.has_reserved_instance]
        ri_instances_running = [a for a in ri_instances if a.is_running]

        # RI instances with AMD savings opportunity
        ri_with_amd_savings = [a for a in ri_instances_running if a.ri_amd_savings > 0]
        total_ri_amd_savings_monthly = sum(
            a.ri_amd_savings for a in ri_with_amd_savings
        )
        total_ri_amd_savings_annual = total_ri_amd_savings_monthly * 12

        # Cost calculations (ONLY for running instances - stopped don't cost)
        current_hourly = sum(a.current_price for a in running_instances)

        # Debug: show sample of running instances and their prices
        logger.debug("Running instances summary:")
        for instance in running_instances[:5]:  # Show first 5
            logger.debug(
                f"  {instance.name} ({instance.instance_type}): ${instance.current_price:.4f}/hr"
            )
        amd_hourly = sum(
            # Priority: direct equivalent > alternative > current price
            (
                a.amd_price
                if a.amd_equivalent and a.amd_price is not None
                else (
                    a.alternative_price
                    if a.amd_alternative and a.alternative_price is not None
                    else a.current_price
                )
            )
            or 0
            for a in running_instances
        )

        current_monthly = current_hourly * 730
        current_annual = current_hourly * 8760
        amd_monthly = amd_hourly * 730
        amd_annual = amd_hourly * 8760

        savings_monthly = current_monthly - amd_monthly
        savings_annual = current_annual - amd_annual
        savings_percent = (
            (savings_monthly / current_monthly * 100) if current_monthly > 0 else 0
        )

        # Extract actual costs from Cost Explorer (global total, last 30 days)
        # Now includes both unblended (actual) and amortized (on-demand equivalent) costs
        has_actual_data = total_ec2_cost is not None and isinstance(
            total_ec2_cost, dict
        )
        actual_unblended = (
            total_ec2_cost["unblended"] if has_actual_data and total_ec2_cost else 0
        )
        actual_amortized = (
            total_ec2_cost["amortized"] if has_actual_data and total_ec2_cost else 0
        )
        actual_discount = (
            total_ec2_cost["discount"] if has_actual_data and total_ec2_cost else 0
        )
        actual_discount_percent = (
            total_ec2_cost["discount_percent"]
            if has_actual_data and total_ec2_cost
            else 0
        )

        unique_types = len({a.instance_type for a in analyses})
        switchable_types = len({a.instance_type for a in switchable_instances})

        return {
            # Instance counts
            "total_instances": len(analyses),
            "running_instances": len(running_instances),
            "stopped_instances": len(stopped_instances),
            "amd_instances": len(running_amd),
            "intel_instances": len(running_intel),
            # Cost metrics (running instances only)
            "current_monthly": current_monthly,
            "current_annual": current_annual,
            "amd_monthly": amd_monthly,
            "amd_annual": amd_annual,
            "savings_monthly": savings_monthly,
            "savings_annual": savings_annual,
            "savings_percent": savings_percent,
            # Actual costs from Cost Explorer (global total, last 30 days)
            "actual_unblended_30day": actual_unblended,  # What you actually pay
            "actual_amortized_30day": actual_amortized,  # What it costs on-demand
            "actual_discount_30day": actual_discount,  # RI/Savings Plan savings
            "actual_discount_percent": actual_discount_percent,
            "has_actual_cost_data": has_actual_data,
            # Reserved Instance metrics
            "ri_instances": len(ri_instances),
            "ri_instances_running": len(ri_instances_running),
            "ri_with_amd_savings": len(ri_with_amd_savings),
            "ri_amd_savings_monthly": total_ri_amd_savings_monthly,
            "ri_amd_savings_annual": total_ri_amd_savings_annual,
            # Type coverage
            "unique_instance_types": unique_types,
            "switchable_types": switchable_types,
            "switchable_coverage_percent": (
                (switchable_types / unique_types * 100) if unique_types > 0 else 0
            ),
        }
