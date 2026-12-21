# Cloud evaluation checklist (run after the EC2 quota blocker is resolved)

Do not count the data integration checks as EC2 tests. Before every run, record UTC time, budget, region and the current ALB URL. Run commands in ~/stocktrack-g30 with AWS_DEFAULT_REGION=us-east-1 and AWS_PAGER=''.

## 1. Healthy targets, AZ placement and security

    aws cloudformation describe-stacks --stack-name stocktrack-g30-compute --query 'Stacks[0].Outputs' --output table
    TG=$(aws cloudformation describe-stacks --stack-name stocktrack-g30-compute --query 'Stacks[0].Outputs[?OutputKey==`TargetGroup`].OutputValue|[0]' --output text)
    URL=$(aws cloudformation describe-stacks --stack-name stocktrack-g30-compute --query 'Stacks[0].Outputs[?OutputKey==`URL`].OutputValue|[0]' --output text)
    aws elbv2 describe-target-health --target-group-arn "$TG"
    aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names stocktrack-g30-asg --query 'AutoScalingGroups[0].Instances[].[InstanceId,AvailabilityZone,LifecycleState,HealthStatus]' --output table
    aws cloudwatch describe-alarms --alarm-name-prefix stocktrack-g30
    aws ec2 describe-security-groups --filters Name=tag:Name,Values=stocktrack-g30-app,stocktrack-g30-alb

Verify both targets report healthy in two distinct AZs. Capture screenshots/logs. Do not use direct EC2 ingress. Check that the ALB forwards to port 8000 and the app security group permits only the ALB SG.

## 2. Functional workflow on deployed ALB

Open the ALB URL from an approved IP. Sign in with demo-admin. Create a new SKU, add a synthetic JPEG/PNG, then sign in as demo-staff and record stock-in/out. Capture product detail, photo, movement history, and corresponding strongly consistent DynamoDB GetItem/Query and S3 HeadObject. Confirm the staff role cannot create products and that unsigned S3 object access fails. Avoid screenshots of passwords, session cookies, keys or unrelated data.

    .venv/bin/python tests/remote.py "$URL" --requests 100 --workers 10 | tee alb-performance.log

Check actual instance headers, successful count and P95. This script logs only non-sensitive host identifiers, not the session token.

## 3. Controlled instance failure (assessment infrastructure event)

Only use a disposable StockTrack instance. First capture group/target health and current test SKU quantity. Start a repeated /health request loop in a second CloudShell tab or run the remote test. Use the command below only after verifying the ASG name and chosen instance belongs to the StockTrack group.

    ID=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names stocktrack-g30-asg --query 'AutoScalingGroups[0].Instances[0].InstanceId' --output text)
    echo "$ID"
    aws autoscaling terminate-instance-in-auto-scaling-group --instance-id "$ID" --no-should-decrement-desired-capacity

Record UTC start and recovery; check that the remaining healthy instance responds, no committed inventory was lost, and a new healthy instance joins. Save actual activity history and timestamps.

    aws autoscaling describe-scaling-activities --auto-scaling-group-name stocktrack-g30-asg --max-items 10
    aws elbv2 describe-target-health --target-group-arn "$TG"

## 4. Automatic scaling

Use a tightly bounded test window. Check ASG min=2, desired=2, max=3, target tracking CPU 50% and ALB 60 requests per target per minute, quota headroom and remaining credits. Run a moderate repeated catalogue read test and observe CPU. A read workload may not saturate CPU because much of the work is DynamoDB I/O. If Systems Manager is permitted, a bounded, controlled synthetic CPU load on only the project's disposable EC2 instances can be used; stop it within 5–7 minutes and monitor alarms. Do not use a manual desired-capacity change as proof of target tracking. Verify a policy-driven scale-out activity, then wait for scale-in. Record observed CPU, instance count, times and activity reasons. If permission or CPU-credit limitations prevent this, report as not demonstrated.

## 5. Recovery test

The data stack has PITR enabled and S3 versioning. For a non-destructive recovery test, restore a table to a uniquely named temporary test table and read a known test item. Never overwrite current tables. Capture the restored item and timestamps, and remove only the temporary restore table after evidence is saved. Retrieve an older S3 version to a temporary local file; compare the checksum instead of overwriting production data. The recovery targets are RTO 30 min and RPO 15 min; these are not results until measured.

## 6. Access and cost

Document the URL used for the demo and only temporary credentials shared privately. Learner Lab may prevent creating a read-only IAM user; ask the lecturer for an authorized alternative rather than supplying account credentials. Push the source to a team-owned Git repository, excluding secrets and logs that include personal data; every member must make their own genuine contributions. Budget: record lab balance before/after tests (including unrelated workloads) and separately estimate StockTrack usage. Remove compute immediately when no longer used: bash infra/pause.sh. Data and release persist, but the ALB URL changes when compute is recreated.
