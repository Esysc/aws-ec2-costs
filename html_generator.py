"""HTML report generation."""

import logging
from datetime import datetime
from typing import Any, Dict, List

from jinja2 import Template

from analyzer import InstanceAnalysis

logger = logging.getLogger(__name__)


HTML_TEMPLATE = """<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>EC2 Cost Optimization Report</title>
    <style>
        * { box-sizing: border-box; }
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            margin: 0;
            padding: 20px;
            background: #f5f5f5;
            color: #333;
        }
        .container { max-width: 1200px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
        h1 { color: #1a73e8; margin-top: 0; border-bottom: 3px solid #1a73e8; padding-bottom: 10px; }
        h2 { color: #202124; margin-top: 30px; border-left: 4px solid #1a73e8; padding-left: 15px; }
        h3 { color: #3c4043; }

        .header-info { color: #666; font-style: italic; margin-bottom: 20px; }

        .summary-boxes {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
            gap: 20px;
            margin: 20px 0;
        }

        .summary-box {
            background: linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%);
            padding: 20px;
            border-radius: 8px;
            border-left: 4px solid #1a73e8;
        }

        .summary-box h3 { margin-top: 0; color: #1a73e8; }
        .summary-box .value { font-size: 28px; font-weight: bold; color: #202124; }
        .summary-box .label { color: #666; font-size: 12px; text-transform: uppercase; margin-top: 5px; }

        .savings-box { background: linear-gradient(135deg, #d4edda 0%, #c3e6cb 100%); border-left-color: #28a745; }
        .savings-box .value { color: #155724; }
        .savings-box h3 { color: #155724; }

        table {
            width: 100%;
            border-collapse: collapse;
            margin: 20px 0;
            font-size: 14px;
        }

        th {
            background: #f8f9fa;
            color: #202124;
            padding: 12px;
            text-align: left;
            font-weight: 600;
            border-bottom: 2px solid #dee2e6;
            position: sticky;
            top: 0;
        }

        td {
            padding: 12px;
            border-bottom: 1px solid #dee2e6;
        }

        tr:hover { background: #f8f9fa; }

        tr.already-amd { background: #d4edda; }
        tr.high-savings { background: #d1ecf1; }
        tr.moderate-savings { background: #d1ecf1; }
        tr.no-savings { background: #fff3cd; }

        .amd-yes { color: #28a745; font-weight: bold; }
        .amd-no { color: #dc3545; font-weight: bold; }

        /* Reserved Instance badge */
        .ri-badge {
            background: linear-gradient(135deg, #e8d5f2 0%, #d4b5e8 100%);
            color: #6a1b9a;
            font-weight: 600;
            padding: 4px 8px;
            border-radius: 4px;
            display: inline-block;
            font-size: 12px;
            border: 1px solid #9c27b0;
            cursor: help;
        }

        /* Migration status colors */
        .status-direct { background: #d4edda; color: #155724; font-weight: bold; padding: 4px 8px; border-radius: 3px; } /* Blue - Direct equivalent */
        .status-alternative { background: #fff3cd; color: #856404; font-weight: bold; padding: 4px 8px; border-radius: 3px; } /* Orange - Alternative only */
        .status-already { background: #d1ecf1; color: #0c5460; font-weight: bold; padding: 4px 8px; border-radius: 3px; } /* Green - Already optimized */
        .status-none { color: #666; }

        .recommendation-box {
            margin: 20px 0;
            padding: 20px;
            border-radius: 8px;
            border-left: 4px solid;
        }

        .recommendation-success { background: #d4edda; border-left-color: #28a745; }
        .recommendation-warning { background: #fff3cd; border-left-color: #ffc107; }
        .recommendation-info { background: #d1ecf1; border-left-color: #17a2b8; }

        .recommendation-box h3 { margin-top: 0; }
        .recommendation-box ul { margin: 10px 0; }
        .recommendation-box li { margin: 5px 0; }

        .type-summary-table td:nth-child(2),
        .type-summary-table td:nth-child(4),
        .type-summary-table td:nth-child(5) { text-align: right; }

        .details-collapsed { cursor: pointer; color: #1a73e8; text-decoration: underline; }
        .details-collapsed:hover { text-decoration: none; }

        .tags-toggle {
            cursor: pointer;
            color: #1a73e8;
            font-weight: 500;
            display: inline-flex;
            align-items: center;
            gap: 5px;
            padding: 4px 8px;
            border-radius: 4px;
            background: #e3f2fd;
            border: 1px solid #90caf9;
        }

        .tags-toggle:hover {
            background: #bbdefb;
        }

        .tags-toggle::before {
            content: "▶";
            display: inline-block;
            transition: transform 0.2s;
            font-size: 10px;
        }

        .tags-toggle.expanded::before {
            transform: rotate(90deg);
        }

        .tags-list {
            background: #f8f9fa;
            padding: 10px;
            border-radius: 4px;
            margin-top: 8px;
            font-size: 12px;
            display: none;
            border: 1px solid #e0e0e0;
        }

        .tags-list.show {
            display: block;
        }

        .tag { display: inline-block; background: #e9ecef; padding: 3px 8px; margin: 2px; border-radius: 3px; }

        .metric-highlight { font-size: 1.3em; font-weight: bold; color: #1a73e8; }

        .footer {
            margin-top: 40px;
            padding-top: 20px;
            border-top: 1px solid #dee2e6;
            color: #666;
            font-size: 12px;
            text-align: center;
        }

        @media print {
            body { background: white; }
            .container { box-shadow: none; }
            tr.already-amd, tr.high-savings, tr.moderate-savings { background: #e8e8e8; }
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>💰 EC2 Instance Cost Optimization Report - AMD Analysis</h1>
        <p class="header-info">
            Region: <strong>{{ region_name }}</strong> ({{ aws_region }})
            | Generated: <strong>{{ generated_at }}</strong>
        </p>

        <!-- Summary Boxes -->
        <div class="summary-boxes">
            <div class="summary-box">
                <h3>📊 Instances</h3>
                <div class="value">{{ summary.running_instances }}</div>
                <div class="label">Running{% if summary.stopped_instances %} (+ {{ summary.stopped_instances }} stopped){% endif %}</div>
                <div class="label" style="margin-top: 8px; font-size: 11px; color: #666;">
                    Total: {{ summary.total_instances }}
                </div>
            </div>

            <div class="summary-box">
                <h3>💻 Processors</h3>
                <div class="value">{{ summary.intel_instances }}</div>
                <div class="label">Intel instances (vs {{ summary.amd_instances }} AMD)</div>
                <div class="label" style="margin-top: 8px; font-size: 11px; color: #666;">
                    Among running instances
                </div>
            </div>

            {% if summary.has_actual_cost_data %}
            <div class="summary-box">
                <h3>💰 Actual Spending</h3>
                <div class="value">${{ "%.2f"|format(summary.actual_unblended_30day) }}</div>
                <div class="label">Last 30 days (with RI/SP discount)</div>
                <div class="label" style="margin-top: 8px; font-size: 11px; color: #666;">
                    On-demand would be ${{ "%.2f"|format(summary.actual_amortized_30day) }}
                    <br>Saving: ${{ "%.2f"|format(summary.actual_discount_30day) }} ({{ "%.0f"|format(summary.actual_discount_percent) }}%)
                </div>
            </div>
            {% else %}
            <div class="summary-box">
                <h3>📈 Estimated Cost</h3>
                <div class="value">${{ "%.2f"|format(summary.current_monthly) }}</div>
                <div class="label">Monthly ({{ "$%.2f"|format(summary.current_annual) }}/year)</div>
                <div class="label" style="margin-top: 8px; font-size: 11px; color: #666;">
                    If running 24/7 (on-demand pricing)
                </div>
            </div>
            {% endif %}

            <div class="summary-box savings-box">
                <h3>✨ Potential Savings</h3>
                <div class="value">${{ "%.2f"|format(summary.savings_monthly) }}</div>
                <div class="label">Monthly ({{ "%.1f"|format(summary.savings_percent) }}% reduction)</div>
                <div class="label" style="margin-top: 8px; font-size: 11px; color: #155724;">
                    By switching to AMD{% if summary.has_actual_cost_data %} (based on real usage){% endif %}
                </div>
            </div>

            {% if summary.ri_instances > 0 %}
            <div class="summary-box" style="background: linear-gradient(135deg, #e8d5f2 0%, #d4b5e8 100%); border-left-color: #9c27b0;">
                <h3 style="color: #7b1fa2;">📋 Reserved Instances</h3>
                <div class="value" style="color: #7b1fa2;">{{ summary.ri_instances_running }}</div>
                <div class="label">Active RI-covered instances</div>
                {% if summary.ri_with_amd_savings > 0 %}
                <div class="label" style="margin-top: 8px; font-size: 11px; color: #6a1b9a;">
                    <strong>Extra AMD opportunity:</strong><br>
                    ${{ "%.2f"|format(summary.ri_amd_savings_monthly) }}/mo more savings possible
                </div>
                {% endif %}
            </div>
            {% endif %}
        </div>

        <!-- Recommendations -->
        {% if summary.savings_monthly >= 50 %}
        <div class="recommendation-box recommendation-success">
            <h3>✅ Significant Savings Opportunity Detected!</h3>
            <p>
                You could save <strong>${{ "%.2f"|format(summary.savings_monthly) }}/month</strong>
                ({{ "$%.2f"|format(summary.savings_annual) }}/year) by switching to AMD-based instances.
            </p>
            <p>This represents a <strong>{{ "%.1f"|format(summary.savings_percent) }}%</strong> cost reduction.</p>
            <p style="font-size: 12px; color: #155724; margin-top: 10px;"><em>💡 This calculation includes both direct AMD equivalents and alternative matches (shown with * in the table)</em></p>
            <p><strong>Action Items:</strong></p>
            <ul>
                <li>Create a migration plan for high-impact instance types</li>
                <li>Test application compatibility with AMD instances</li>
                <li>Plan a phased migration to minimize downtime</li>
                <li>Monitor performance metrics after migration</li>
            </ul>
        </div>
        {% elif summary.savings_monthly >= 10 %}
        <div class="recommendation-box recommendation-warning">
            <h3>⚠️ Moderate Savings Available</h3>
            <p>
                You could save <strong>${{ "%.2f"|format(summary.savings_monthly) }}/month</strong>
                ({{ "$%.2f"|format(summary.savings_annual) }}/year) by switching to AMD instances.
            </p>
            <p style="font-size: 12px; color: #856404; margin-top: 10px;"><em>💡 This calculation includes both direct AMD equivalents and alternative matches (shown with * in the table)</em></p>
            <p><strong>Recommendation:</strong> Consider AMD migration during your next infrastructure refresh cycle.</p>
        </div>
        {% else %}
        <div class="recommendation-box recommendation-info">
            <h3>ℹ️ Cost Already Optimized</h3>
            <p>Your current configuration is already well-optimized regarding AMD vs Intel choices.</p>
            <p>Potential savings: {{ "$%.2f"|format(summary.savings_monthly) }}/month ({{ "%.1f"|format(summary.savings_percent) }}%)</p>
            <p style="font-size: 12px; color: #0c5460; margin-top: 10px;"><em>💡 This calculation includes both direct AMD equivalents and alternative matches (shown with * in the table)</em></p>
        </div>
        {% endif %}

        <div class="recommendation-box recommendation-info">
            <h3>📊 Migration Coverage</h3>
            <p>
                <strong>{{ summary.switchable_types }}</strong> out of
                <strong>{{ summary.unique_instance_types }}</strong> instance types
                ({{ "%.0f"|format(summary.switchable_coverage_percent) }}%) have AMD equivalents available.
            </p>
        </div>

        <!-- Instance Details Table -->
        <h2>Running Instances</h2>
        <p style="color: #666; font-size: 13px;">
            <strong>Note:</strong> Only <strong>running instances</strong> incur costs. Stopped instances are listed separately below.
            {% if summary.has_actual_cost_data %}<br><strong>Actual Cost</strong> column shows real spending from AWS Cost Explorer (last 30 days).{% endif %}
        </p>
        <table>
            <thead>
                <tr>
                    <th>Instance Name</th>
                    <th>Tags</th>
                    <th>Instance ID</th>
                    <th>Type</th>
                    <th>State</th>
                    <th>CPU</th>
                    {% if summary.has_actual_cost_data %}<th>Actual Cost (30d)</th>{% endif %}
                    <th>Est. Cost/hr</th>
                    <th>AMD Alt.</th>
                    <th>AMD Cost/hr</th>
                    <th>Potential Savings/mo</th>
                    <th>Reserved Instance</th>
                </tr>
            </thead>
            <tbody>
                {% for instance in instances %}
                {% if instance.is_running %}
                <tr class="{{ instance.savings_class }}">
                    <td>{{ instance.name }}</td>
                    <td>
                        {% if instance.tags %}
                            <div class="tags-container">
                                <span class="tags-toggle" onclick="toggleTags(event)">{{ instance.tags|length }} tags</span>
                                <div class="tags-list">
                                    {% for tag in instance.tags %}
                                        <span class="tag"><strong>{{ tag['Key'] }}</strong>: {{ tag['Value'] }}</span>
                                    {% endfor %}
                                </div>
                            </div>
                        {% else %}
                            <span style="color: #999;">No tags</span>
                        {% endif %}
                    </td>
                    <td><code>{{ instance.instance_id }}</code></td>
                    <td>{{ instance.instance_type }}</td>
                    <td>{{ instance.state }}</td>
                    <td>
                        {% if instance.is_amd %}
                            <span class="amd-yes">AMD</span>
                        {% else %}
                            <span class="amd-no">Intel</span>
                        {% endif %}
                    </td>
                    {% if summary.has_actual_cost_data %}
                    <td>
                        {% if instance.actual_cost_monthly %}
                            <strong>${{ "%.2f"|format(instance.actual_cost_monthly) }}</strong>
                        {% else %}
                            <span style="color: #999;">No data</span>
                        {% endif %}
                    </td>
                    {% endif %}
                    <td>${{ "%.4f"|format(instance.current_price) }}</td>
                    <td>
                        {% if instance.amd_equivalent %}
                            <span class="amd-yes">{{ instance.amd_equivalent }}</span>
                        {% elif instance.amd_alternative %}
                            <span class="amd-yes" title="{{ instance.alternative_reasoning }}">{{ instance.amd_alternative }} *</span>
                        {% else %}
                            {% if instance.is_amd %}
                                Already AMD
                            {% else %}
                                Not available
                            {% endif %}
                        {% endif %}
                    </td>
                    <td>
                        {% if instance.amd_price %}
                            ${{ "%.4f"|format(instance.amd_price) }}
                        {% elif instance.alternative_price %}
                            ${{ "%.4f"|format(instance.alternative_price) }} *
                        {% else %}
                            —
                        {% endif %}
                    </td>
                    <td>
                        {% if instance.can_switch_to_amd %}
                            <strong>${{ "%.2f"|format(instance.monthly_savings) }}</strong>
                            ({{ "%.1f"|format(instance.percent_savings) }}%)
                        {% elif instance.amd_alternative and instance.alternative_savings > 0 %}
                            <strong>${{ "%.2f"|format(instance.alternative_savings) }}</strong> *
                        {% else %}
                            —
                        {% endif %}
                    </td>
                    <td>
                        {% if instance.has_reserved_instance %}
                            <span class="ri-badge" title="RI Type: {{ instance.reserved_instance_type }}; Tenancy: {{ instance.reserved_instance_tenancy }}">
                                ✓ {{ instance.reserved_instance_type }}
                            </span>
                            {% if instance.ri_amd_savings > 0 %}
                                <div style="font-size: 11px; color: #155724; margin-top: 4px;" title="Estimated RI-level savings if migrated to AMD RI (based on account discount rate)">
                                    <strong>+${{ "%.2f"|format(instance.ri_amd_savings) }}/mo</strong><br>with AMD RI
                                </div>
                            {% endif %}
                        {% else %}
                            <span style="color: #999;">On-Demand</span>
                        {% endif %}
                    </td>
                </tr>
                {% endif %}
                {% endfor %}
            </tbody>
        </table>

        <p style="color: #666; font-size: 12px; margin-top: 10px; padding: 10px; background: #f8f9fa; border-left: 3px solid #17a2b8; border-radius: 4px;">
            <strong>Note:</strong> Entries marked with <strong>*</strong> indicate <strong>Alternative AMD matches</strong> (closest match found when no direct equivalent exists and only when cheaper).
            These alternatives have similar vCPU and memory specs but may differ slightly. Hover over the alternative type for details. If no asterisk appears but an Intel instance has no AMD equivalent, it means all closest AMD alternatives would be more expensive.
        </p>

        <!-- Stopped Instances Section -->
        {% set stopped_count = instances|selectattr("is_stopped")|list|length %}
        {% if stopped_count > 0 %}
        <h2>Stopped Instances ({{ stopped_count }})</h2>
        <div class="recommendation-box recommendation-info">
            <h3>ℹ️ Stopped Instances - No Cost Impact</h3>
            <p>
                The following <strong>{{ stopped_count }}</strong> instances are currently stopped.
                <strong>Stopped instances do not incur costs</strong>, but may be restarted in the future.
                You may want to review their processor type for future cost optimization.
            </p>
        </div>
        <table>
            <thead>
                <tr>
                    <th>Instance Name</th>
                    <th>Tags</th>
                    <th>Instance ID</th>
                    <th>Type</th>
                    <th>CPU</th>
                    <th>Potential Cost/hr (if running)</th>
                    <th>AMD Alt.</th>
                    <th>Reserved Instance</th>
                </tr>
            </thead>
            <tbody>
                {% for instance in instances %}
                {% if instance.is_stopped %}
                <tr style="background: #f0f0f0; opacity: 0.8;">
                    <td>{{ instance.name }}</td>
                    <td>
                        {% if instance.tags %}
                            <div class="tags-container">
                                <span class="tags-toggle" onclick="toggleTags(event)">{{ instance.tags|length }} tags</span>
                                <div class="tags-list">
                                    {% for tag in instance.tags %}
                                        <span class="tag"><strong>{{ tag['Key'] }}</strong>: {{ tag['Value'] }}</span>
                                    {% endfor %}
                                </div>
                            </div>
                        {% else %}
                            <span style="color: #999;">No tags</span>
                        {% endif %}
                    </td>
                    <td><code>{{ instance.instance_id }}</code></td>
                    <td>{{ instance.instance_type }}</td>
                    <td>
                        {% if instance.is_amd %}
                            <span class="amd-yes">AMD</span>
                        {% else %}
                            <span class="amd-no">Intel</span>
                        {% endif %}
                    </td>
                    <td>${{ "%.4f"|format(instance.current_price) }} <em>(if restarted)</em></td>
                    <td>
                        {% if instance.amd_equivalent %}
                            <span class="amd-yes">{{ instance.amd_equivalent }}</span>
                        {% elif instance.amd_alternative %}
                            <span class="amd-yes" title="{{ instance.alternative_reasoning }}">{{ instance.amd_alternative }} *</span>
                        {% else %}
                            {% if instance.is_amd %}
                                Already AMD
                            {% else %}
                                Not available
                            {% endif %}
                        {% endif %}
                    </td>
                    <td>
                        {% if instance.has_reserved_instance %}
                            <span class="ri-badge" title="RI Type: {{ instance.reserved_instance_type }}; Tenancy: {{ instance.reserved_instance_tenancy }}">
                                ✓ {{ instance.reserved_instance_type }}
                            </span>
                            {% if instance.ri_amd_savings > 0 %}
                                <div style="font-size: 11px; color: #155724; margin-top: 4px;" title="Estimated RI-level savings if migrated to AMD RI (based on account discount rate)">
                                    <strong>+${{ "%.2f"|format(instance.ri_amd_savings) }}/mo</strong><br>with AMD RI
                                </div>
                            {% endif %}
                        {% else %}
                            <span style="color: #999;">On-Demand</span>
                        {% endif %}
                    </td>
                </tr>
                {% endif %}
                {% endfor %}
            </tbody>
        </table>
        {% endif %}

        <!-- Cost Analysis Summary -->
        <h2>Cost Analysis Summary</h2>
        <table>
            <tr>
                <th>Scenario</th>
                <th>Monthly Cost</th>
                <th>Annual Cost</th>
                <th>Savings</th>
            </tr>
            <tr>
                <td><strong>Current Configuration (All Intel)</strong></td>
                <td>${{ "%.2f"|format(summary.current_monthly) }}</td>
                <td>${{ "%.2f"|format(summary.current_annual) }}</td>
                <td>—</td>
            </tr>
            <tr style="background: #d4edda;">
                <td><strong>Optimized (AMD Where Available)</strong></td>
                <td>${{ "%.2f"|format(summary.amd_monthly) }}</td>
                <td>${{ "%.2f"|format(summary.amd_annual) }}</td>
                <td>
                    <strong style="color: #155724;">
                        ${{ "%.2f"|format(summary.savings_monthly) }}/mo
                        (${{ "%.2f"|format(summary.savings_annual) }}/yr)
                    </strong>
                </td>
            </tr>
        </table>

        <!-- Instance Type Summary -->
        <h2>Instance Type Summary</h2>
        <table class="type-summary-table">
            <thead>
                <tr>
                    <th>Instance Type</th>
                    <th>Count (Running)</th>
                    <th>CPU Type</th>
                    <th>AMD Equivalent</th>
                    <th>AMD Savings/hr</th>
                    <th>ARM Equivalent</th>
                    <th>ARM Savings/hr</th>
                </tr>
            </thead>
            <tbody>
                {% for type_data in type_summary %}
                <tr>
                    <td><code>{{ type_data.type }}</code></td>
                    <td>{{ type_data.count }}</td>
                    <td>
                        {% if type_data.is_amd %}
                            <span class="amd-yes">AMD</span>
                        {% elif type_data.is_arm %}
                            <span class="amd-yes">ARM</span>
                        {% else %}
                            <span class="amd-no">Intel/x86</span>
                        {% endif %}
                    </td>
                    <td>
                        {% if type_data.amd_equivalent %}
                            <span class="status-{% if type_data.is_amd %}already{% else %}direct{% endif %}" title="Direct AMD equivalent">{{ type_data.amd_equivalent }}</span>
                        {% elif type_data.amd_alternative %}
                            <span class="status-alternative" title="{{ type_data.alternative_reasoning }}">{{ type_data.amd_alternative }} *</span>
                        {% elif type_data.is_amd %}
                            <span class="status-already" title="Already AMD-based">Already AMD</span>
                        {% else %}
                            —
                        {% endif %}
                    </td>
                    <td>
                        {% if type_data.can_switch %}
                            <strong>${{ "%.4f"|format(type_data.hourly_savings) }}</strong>
                        {% else %}
                            —
                        {% endif %}
                    </td>
                    <td>
                        {% if type_data.arm_equivalent %}
                            <span class="status-{% if type_data.is_arm %}already{% else %}direct{% endif %}" title="Direct ARM equivalent">{{ type_data.arm_equivalent }}</span>
                        {% elif type_data.arm_alternative %}
                            <span class="status-alternative" title="{{ type_data.arm_alternative_reasoning }}">{{ type_data.arm_alternative }} *</span>
                        {% elif type_data.is_arm %}
                            <span class="status-already" title="Already ARM-based">Already ARM</span>
                        {% else %}
                            —
                        {% endif %}
                    </td>
                    <td>
                        {% if type_data.can_switch_arm %}
                            <strong>${{ "%.4f"|format(type_data.arm_hourly_savings) }}</strong>
                        {% else %}
                            —
                        {% endif %}
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>

        <div class="footer">
            <p><strong>📝 About Pricing:</strong> {% if summary.has_actual_cost_data %}Actual costs are from AWS Cost Explorer (last 30 days) and reflect real usage patterns, discounts, and Reserved Instances. {% endif %}Estimated hourly costs use on-demand pricing for Linux shared tenancy. Costs may vary slightly between reports due to:</p>
            <ul style="text-align: left; display: inline-block; font-size: 11px;">
                <li>AWS pricing API updates (rare)</li>
                <li>Regional pricing variations</li>
                <li>Discount programs or reserved instances{% if not summary.has_actual_cost_data %} (not reflected in on-demand pricing){% endif %}</li>
                {% if summary.has_actual_cost_data %}<li>Usage patterns and actual runtime (Cost Explorer reflects real usage)</li>{% endif %}
            </ul>
            {% if not summary.has_actual_cost_data %}
            <p style="margin-top: 15px; color: #856404; background: #fff3cd; padding: 10px; border-radius: 4px; border-left: 3px solid #ffc107;">
                <strong>💡 Tip:</strong> This report uses estimated costs based on 24/7 runtime.
                Enable Cost Explorer API access (IAM permission: <code>ce:GetCostAndUsage</code>) to see <strong>actual spending</strong> from your AWS bills.
            </p>
            {% endif %}
        </div>
    </div>

    <script>
        function toggleTags(event) {
            event.stopPropagation();
            const toggle = event.target;
            const container = toggle.closest('.tags-container');
            const tagsList = container.querySelector('.tags-list');

            toggle.classList.toggle('expanded');
            tagsList.classList.toggle('show');
        }
    </script>
</body>
</html>
"""


class HTMLReportGenerator:
    """Generates HTML reports."""

    def __init__(self, config):
        """Initialize HTML report generator.

        Args:
            config: Configuration for the report generator.
        """
        self.config = config

    def _calculate_switch_savings(
        self,
        current_price: float,
        equivalent: str,
        equivalent_price: float,
        alternative: str,
        alternative_price: float,
        is_same_vendor: bool,
    ) -> tuple[bool, bool, float]:
        """Calculate if switching is viable and the savings amount.

        Returns:
            Tuple of (can_switch_direct, can_switch_alternative, hourly_savings)
        """
        # Check for direct equivalent
        can_switch = bool(
            equivalent and equivalent_price and not is_same_vendor and current_price > 0
        )

        # Check for alternative if no direct equivalent
        can_switch_alternative = bool(
            not can_switch
            and alternative
            and alternative_price
            and not is_same_vendor
            and current_price > 0
        )

        hourly_savings = 0.0
        if can_switch:
            hourly_savings = current_price - equivalent_price
            # Only show as viable switch if there's actual savings (positive)
            if hourly_savings <= 0:
                can_switch = False
                hourly_savings = 0.0
        elif can_switch_alternative:
            hourly_savings = current_price - alternative_price
            # Only show as viable switch if there's actual savings (positive)
            if hourly_savings <= 0:
                can_switch_alternative = False
                hourly_savings = 0.0

        return can_switch, can_switch_alternative, hourly_savings

    def generate(
        self,
        analyses: List[InstanceAnalysis],
        summary: Dict[str, Any],
    ) -> str:
        """Generate HTML report."""
        logger.info("Generating HTML report...")

        # Prepare type summary
        type_map: Dict[str, Dict[str, Any]] = {}
        for analysis in analyses:
            if analysis.instance_type not in type_map:
                type_map[analysis.instance_type] = {
                    "type": analysis.instance_type,
                    "count": 0,
                    "current_price": analysis.current_price,
                    "amd_price": analysis.amd_price,
                    "amd_equivalent": analysis.amd_equivalent,
                    "amd_alternative": analysis.amd_alternative,
                    "alternative_price": analysis.alternative_price,
                    "alternative_reasoning": analysis.alternative_reasoning,
                    "is_amd": analysis.is_amd,
                    "arm_price": analysis.arm_price,
                    "arm_equivalent": analysis.arm_equivalent,
                    "arm_alternative": analysis.arm_alternative,
                    "arm_alternative_price": analysis.arm_alternative_price,
                    "arm_alternative_reasoning": analysis.arm_alternative_reasoning,
                    "is_arm": analysis.is_arm,
                    "running_count": 0,
                }

            type_map[analysis.instance_type]["count"] += 1
            if analysis.is_running:
                type_map[analysis.instance_type]["running_count"] += 1

        type_summary = []
        for type_data in sorted(type_map.values(), key=lambda x: x["type"]):
            # Calculate AMD switching viability and savings
            (
                can_switch,
                can_switch_alternative,
                hourly_savings,
            ) = self._calculate_switch_savings(
                current_price=float(type_data["current_price"]),
                equivalent=str(type_data["amd_equivalent"] or ""),
                equivalent_price=float(type_data["amd_price"] or 0),
                alternative=str(type_data["amd_alternative"] or ""),
                alternative_price=float(type_data["alternative_price"] or 0),
                is_same_vendor=bool(type_data["is_amd"]),
            )

            # Calculate ARM switching viability and savings
            (
                can_switch_arm,
                can_switch_arm_alternative,
                arm_hourly_savings,
            ) = self._calculate_switch_savings(
                current_price=float(type_data["current_price"]),
                equivalent=str(type_data["arm_equivalent"] or ""),
                equivalent_price=float(type_data["arm_price"] or 0),
                alternative=str(type_data["arm_alternative"] or ""),
                alternative_price=float(type_data["arm_alternative_price"] or 0),
                is_same_vendor=bool(type_data["is_arm"]),
            )

            # Determine AMD migration status for color coding
            amd_status = "none"
            if type_data["is_amd"]:
                amd_status = "already"  # Green - already AMD
            elif can_switch:
                amd_status = "direct"  # Blue - direct equivalent
            elif can_switch_alternative:
                amd_status = "alternative"  # Orange - alternative only

            # Determine ARM migration status for color coding
            arm_status = "none"
            if type_data["is_arm"]:
                arm_status = "already"  # Green - already ARM
            elif can_switch_arm:
                arm_status = "direct"  # Blue - direct equivalent
            elif can_switch_arm_alternative:
                arm_status = "alternative"  # Orange - alternative only

            type_summary.append(
                {
                    "type": type_data["type"],
                    "count": type_data["running_count"],
                    "current_price": type_data["current_price"],
                    "amd_price": type_data["amd_price"],
                    "amd_equivalent": type_data["amd_equivalent"],
                    "amd_alternative": type_data["amd_alternative"],
                    "alternative_price": type_data["alternative_price"],
                    "alternative_reasoning": type_data["alternative_reasoning"],
                    "is_amd": type_data["is_amd"],
                    "can_switch": can_switch,
                    "hourly_savings": hourly_savings,
                    "amd_status": amd_status,
                    "arm_price": type_data["arm_price"],
                    "arm_equivalent": type_data["arm_equivalent"],
                    "arm_alternative": type_data["arm_alternative"],
                    "arm_alternative_price": type_data["arm_alternative_price"],
                    "arm_alternative_reasoning": type_data["arm_alternative_reasoning"],
                    "is_arm": type_data["is_arm"],
                    "can_switch_arm": can_switch_arm,
                    "arm_hourly_savings": arm_hourly_savings,
                    "arm_status": arm_status,
                }
            )

        template = Template(HTML_TEMPLATE)
        html = template.render(
            region_name=self.config.get_region_display_name(self.config.aws_region),
            aws_region=self.config.aws_region,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S UTC"),
            instances=sorted(analyses, key=lambda x: x.name),
            summary=summary,
            type_summary=type_summary,
        )

        return html

    def save(self, html: str, output_path: str) -> None:
        """Save HTML to file."""
        with open(output_path, "w") as f:
            f.write(html)
        logger.info(f"Report saved to {output_path}")
