# Quick Start Guide

Get the EC2 Cost Analyzer up and running in 5 minutes.

## 1. Install Dependencies (1 minute)

```bash
cd check_ec2_python
pip install -r requirements.txt
```

## 2. Configure AWS (if needed)

The tool uses standard AWS credential chains. Choose one:

### Option A: Default Profile
```bash
# Already configured if you've used AWS CLI
aws sts get-caller-identity  # Verify
python main.py               # Run
```

### Option B: Specific Profile
```bash
export AWS_PROFILE=my-profile
python main.py
```

### Option C: Assume Role
```bash
export AWS_PROFILE=prod
export AWS_ROLE_ARN=arn:aws:iam::123456789:role/MyRole
python main.py
```

## 3. Run Analysis (2 minutes)

```bash
# Basic - uses default region (eu-west-1)
python main.py

# Specify region
python main.py --region us-east-1

# With verbose output
python main.py --verbose

# Custom output file
python main.py --output my_report.html
```

Done! Your report is ready: `ec2_cost_report.html`

## 4. View Report

```bash
# Open in browser
open ec2_cost_report.html                    # macOS
xdg-open ec2_cost_report.html               # Linux
start ec2_cost_report.html                  # Windows

# Or copy to web server
cp ec2_cost_report.html /var/www/html/
```

## Common Scenarios

### Schedule Daily Analysis

```bash
# Add to crontab
0 9 * * * cd /opt/ec2-analyzer && python check_ec2_python/main.py --output /var/www/html/ec2_report.html

# Or use in Lambda
# (See AWS documentation for setup)
```

### Analyze Multiple Regions

```bash
for region in us-east-1 eu-west-1 ap-southeast-1; do
  echo "Analyzing $region..."
  python main.py --region $region --output report_$region.html
done
```

### Debug Issues

```bash
# See detailed logs
python main.py --verbose 2>&1 | tee debug.log

# Check AWS permissions
aws ec2 describe-instances --query 'Reservations[0:2]'

# Verify pricing API access
aws pricing get-products --service-code AmazonEC2 --max-items 1
```

## What The Report Shows

### Summary Boxes (Top)
- 📊 **Instances**: Running count and total
- 💻 **Processors**: Intel vs AMD breakdown
- 📈 **Current Cost**: Monthly and annual spend
- ✨ **Potential Savings**: Monthly savings and percentage reduction

### Instance Table
- Details for each instance
- Current and AMD prices
- Potential monthly savings
- Color-coded by savings amount (green=high, yellow=moderate, red=none)

### Cost Analysis
- Current configuration cost
- Optimized (all-AMD) cost
- Side-by-side comparison

### Instance Type Summary
- Aggregated by type
- AMD migration coverage
- Per-instance hourly savings


## Performance Expectations

| Factor | Time |
|--------|------|
| Small deployment (1-10 instances) | 15-30 sec |
| Medium deployment (10-50 instances) | 30-60 sec |
| Large deployment (50-200+ instances) | 60-120 sec |

**First run** caches pricing data.
**Subsequent runs** use cache (24h TTL by default).

## Cost Savings Tips

1. **Use caching** - Subsequent runs are faster and avoid API costs
   ```bash
   python main.py  # Caches data
   python main.py  # Uses cache (free!)
   ```

2. **Extend cache TTL** - For stable environments
   ```bash
   python main.py --cache-ttl 72  # 3-day cache
   ```

3. **Reduce workers** - If hitting API limits
   ```bash
   python main.py --max-workers 2  # Slower but less bursty
   ```

## Troubleshooting

| Problem | Solution |
|---------|----------|
| **Slow** | Run twice (first caches, second uses cache) |
| **No instances found** | Check region with `aws ec2 describe-instances --region us-east-1` |
| **Permission denied** | Verify AWS credentials with `aws sts get-caller-identity` |
| **No price data** | Some regions/types may not have pricing available |
| **Different results than bash** | Clear cache: `rm -rf .cache/ec2_analyzer` |

## Need Help?

```bash
# See all options
python main.py --help

# Verbose output
python main.py --verbose

# Test AWS connection
aws ec2 describe-instances --max-results 1
```

---

**You're ready to analyze! 🎉**

Start with:
```bash
python main.py
```

Then open `ec2_cost_report.html` in your browser.
