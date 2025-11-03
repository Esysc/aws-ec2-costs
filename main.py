#!/usr/bin/env python3
"""Main entry point for EC2 cost analyzer."""

import logging
import sys

import click

from analyzer import CostAnalyzer
from config import AnalyzerConfig
from html_generator import HTMLReportGenerator


# Setup logging
def setup_logging(verbose: bool = False) -> None:
    """Configure logging."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )


@click.command()
@click.option(
    "--region",
    default="eu-west-1",
    help="AWS region to analyze (default: eu-west-1)",
    envvar="AWS_REGION",
)
@click.option(
    "--profile",
    default=None,
    help="AWS profile to use",
    envvar="AWS_PROFILE",
)
@click.option(
    "--output",
    default="ec2_cost_report.html",
    help="Output HTML file path",
)
@click.option(
    "--verbose",
    is_flag=True,
    help="Enable verbose logging",
)
@click.option(
    "--cache-ttl",
    default=24,
    help="Cache TTL in hours (default: 24)",
)
@click.option(
    "--max-workers",
    default=5,
    help="Max concurrent API calls (default: 5)",
)
def main(
    region: str,
    profile: str,
    output: str,
    verbose: bool,
    cache_ttl: int,
    max_workers: int,
) -> int:
    """Analyze EC2 instances and generate cost optimization report.

    This tool analyzes your EC2 infrastructure and identifies
    potential cost savings by switching to AMD-based instances.
    """
    setup_logging(verbose)
    logger = logging.getLogger(__name__)

    try:
        logger.info("=" * 60)
        logger.info("EC2 Cost Analyzer v2.0")
        logger.info("=" * 60)

        # Create config
        config = AnalyzerConfig(
            aws_region=region,
            aws_profile=profile,
            output_file=output,
            cache_ttl_hours=cache_ttl,
            max_workers=max_workers,
        )

        logger.info(f"AWS Region: {config.aws_region}")
        logger.info(f"AWS Profile: {config.aws_profile or 'default'}")
        logger.info(f"Output: {config.output_file}")

        # Run analysis
        analyzer = CostAnalyzer(config)
        analyses = analyzer.analyze_all_instances()
        summary = analyzer.calculate_summary(analyses, analyzer.total_ec2_cost)

        # Generate report
        generator = HTMLReportGenerator(config)
        html = generator.generate(analyses, summary)
        generator.save(html, config.output_file)

        # Print summary
        logger.info("=" * 60)
        logger.info("ANALYSIS SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Total instances: {summary['total_instances']}")
        logger.info(f"Running instances: {summary['running_instances']}")
        logger.info(f"Intel instances: {summary['intel_instances']}")
        logger.info(f"AMD instances: {summary['amd_instances']}")
        logger.info("")
        logger.info("COST ANALYSIS (On-Demand pricing):")
        logger.info(f"  Estimated monthly cost: ${summary['current_monthly']:.2f}")
        logger.info(f"  Potential monthly savings: ${summary['savings_monthly']:.2f}")
        logger.info(f"  Potential annual savings: ${summary['savings_annual']:.2f}")
        logger.info(f"  Savings percentage: {summary['savings_percent']:.1f}%")

        # Show actual vs estimated comparison
        if summary["has_actual_cost_data"]:
            actual_unblended = summary["actual_unblended_30day"]
            actual_amortized = summary["actual_amortized_30day"]
            actual_discount = summary["actual_discount_30day"]
            discount_pct = summary["actual_discount_percent"]

            logger.info("")
            logger.info("COST EXPLORER DATA (AWS Billing):")
            logger.info(f"  Actual spending (last 30 days): ${actual_unblended:.2f}")
            logger.info(f"  On-Demand equivalent: ${actual_amortized:.2f}")
            logger.info(
                f"  RI/Savings Plan savings: ${actual_discount:.2f} ({discount_pct:.1f}%)"
            )
            logger.info("")
            logger.info(
                "  💡 INSIGHT: Your AWS account has Reserved Instances or Savings Plans"
            )
            logger.info(
                f"     providing ~{discount_pct:.0f}%% discount vs On-Demand pricing"
            )

        # Show Reserved Instance metrics
        if summary["ri_instances"] > 0:
            ri_count = summary["ri_instances_running"]
            ri_amd_count = summary["ri_with_amd_savings"]
            ri_amd_monthly = summary["ri_amd_savings_monthly"]
            ri_amd_annual = summary["ri_amd_savings_annual"]

            logger.info("")
            logger.info("RESERVED INSTANCE ANALYSIS:")
            logger.info(f"  Total RI-covered instances: {ri_count} (running)")

            if ri_amd_count > 0:
                logger.info(f"  RI instances with AMD upgrade path: {ri_amd_count}")
                logger.info(
                    f"  Additional monthly savings (RI → AMD): ${ri_amd_monthly:.2f}"
                )
                logger.info(
                    f"  Additional annual savings (RI → AMD): ${ri_amd_annual:.2f}"
                )
                logger.info("")
                logger.info(
                    "  💡 OPPORTUNITY: Even with RIs, switching to AMD equivalents can"
                )
                logger.info(
                    f"     provide an extra ${ri_amd_monthly:.2f}/month in savings!"
                )

        logger.info("=" * 60)
        logger.info(f"✅ Report generated: {config.output_file}")

        return 0

    except Exception as e:
        logger.error(f"❌ Error: {e}", exc_info=verbose)
        return 1


if __name__ == "__main__":
    sys.exit(main())
