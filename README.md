# StockTrack — CSC3074 Group 30

A Flask inventory system with EC2, an Application Load Balancer, Auto Scaling, DynamoDB, S3 and CloudWatch. It uses a pre-existing Learner Lab instance profile rather than embedded credentials.

## Layout

- `app.py`: web routes, authentication, validation and role checks
- `store.py`: DynamoDB and private S3 persistence; atomic stock movements
- `templates/`, `static/`: web interface
- `infra/data.yaml`: durable data stack; bucket versioning, public-access block, TLS enforcement, DynamoDB PITR and session TTL
- `infra/compute.yaml`: VPC, two subnets/AZs, security groups, ALB, launch template, ASG, health checks and alarms
- `infra/deploy.sh`: deploy data, publish immutable release, deploy compute
- `infra/pause.sh`: delete disposable compute stack, retain data
- `tests/`: in-process and deployed ALB integration/performance tests
- `infra/seed.py`: creates temporary demo accounts
- `infra/evaluate.md`: evaluation checklist
- `evidence/`: transcribed observations from actual lab runs, with infrastructure identifiers omitted

## Deploy (AWS Academy CloudShell, us-east-1)

Check Learner Lab credits and concurrent instance limits first. Never delete unrelated resources. The deployment assumes permission to create CloudFormation stacks and use LabInstanceProfile.

```bash
cd ~/stocktrack-g30
export AWS_DEFAULT_REGION=us-east-1 AWS_PAGER=''
bash infra/deploy.sh data
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
umask 077
.venv/bin/python infra/seed.py > demo-accounts.txt
export BUCKET="$(head -1 release-info.txt)"
export TABLE_PREFIX=stocktrack-g30
.venv/bin/python tests/integration.py | tee integration.log
```

Never commit credentials. If demo accounts exist, do not overwrite the credential file inadvertently; intentionally reset with `infra/seed.py --reset` if necessary. Share only temporary demo credentials privately with authorized assessors.

Deploy the compute stack only after confirming at least three free EC2 instance slots (2 baseline, 1 scale-out). Substitute an authorized IPv4 CIDR. Use synthetic data only; the lab HTTP endpoint does not encrypt browser-to-ALB traffic. Do not reuse personal passwords.

```bash
bash infra/deploy.sh compute APPROVED_IP/32
aws cloudformation describe-stacks --stack-name stocktrack-g30-compute --query 'Stacks[0].Outputs' --output table
```

Wait for two healthy targets across two zones. Capture real terminal or console evidence; test actual browser interaction, cross-instance session, traffic distribution, replacement and automatic scaling. Record any failed tests honestly.

When done, remove the compute stack to avoid charges:

```bash
bash infra/pause.sh
```

The data stack is retained; recreated compute gets a new URL. Deleting the data stack may leave retained buckets/tables. Do not delete them before marking and backup unless the entire team agrees.

## AI use

OpenAI ChatGPT assisted with architecture, code, infrastructure templates, troubleshooting, and test drafting. Group members must review, run, understand, and document the code and their own genuine contributions; no test result or commit is to be invented.

## 21 December 2026 deployment observations

The initial lab's compute stack could not retain new instances; data integration (24 checks) and non-destructive recovery tests were completed. The second lab's deployment succeeded: 11 live ALB integration checks passed, 100 of 100 catalogue requests succeeded across the baseline two hosts, and the ASG replaced a terminated target while all 100 health requests succeeded. ALB request-target tracking increased desired capacity from two to three; three targets were subsequently healthy. Automatic scale-in was not observed. See the evidence directory for the recorded observations and limits. These are transcriptions, not direct log exports. Do not assume the temporary deployment or endpoint is still active.

## Import and authorship note

The application/test files and infrastructure/evidence were imported on 21 December 2026 from existing group ChatGPT-assisted project material. The former were uploaded through Egan's account and the latter through Lee's account. Commit timestamps record the uploads, not original development dates or proof of individual authorship. The agreed work allocation is equal: Lee covers architecture, cloud infrastructure, deployment and operational tests; Egan covers application, data services and functional tests. Both members must verify and document their actual contributions.
