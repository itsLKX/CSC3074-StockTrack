#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export AWS_PAGER='' AWS_DEFAULT_REGION=us-east-1
PREFIX=stocktrack-g30
DATA="$PREFIX-data"
COMPUTE="$PREFIX-compute"
MODE="${1:-data}"
if [[ "$MODE" == data ]]; then
  aws cloudformation deploy --stack-name "$DATA" --template-file infra/data.yaml --no-fail-on-empty-changeset --tags Project=StockTrack-G30
  BUCKET=$(aws cloudformation describe-stacks --stack-name "$DATA" --query 'Stacks[0].Outputs[?OutputKey==`BucketName`].OutputValue|[0]' --output text)
  echo "$BUCKET"
  python3 - <<'PY'
import zipfile,pathlib
with zipfile.ZipFile('release.zip','w',zipfile.ZIP_DEFLATED) as z:
 for path in [pathlib.Path('app.py'),pathlib.Path('store.py'),pathlib.Path('requirements.txt'),*pathlib.Path('templates').glob('*.html'),*pathlib.Path('static').glob('*')]:
  z.write(path,path.as_posix())
PY
  HASH=$(sha256sum release.zip | cut -c1-16)
  KEY="releases/$HASH.zip"
  aws s3 cp release.zip "s3://$BUCKET/$KEY" --only-show-errors
  printf '%s\n%s\n' "$BUCKET" "$KEY" > release-info.txt
  echo "Release $KEY uploaded privately"
elif [[ "$MODE" == compute ]]; then
  CIDR="${2:?Supply an approved demo IPv4 CIDR}"
  readarray -t RELEASE <release-info.txt
  aws cloudformation deploy --stack-name "$COMPUTE" --template-file infra/compute.yaml --parameter-overrides "Bucket=${RELEASE[0]}" "ReleaseKey=${RELEASE[1]}" "DemoCidr=$CIDR" --no-fail-on-empty-changeset --tags Project=StockTrack-G30
  # CPU can be credit-limited on t3.micro; request tracking complements CPU.
  TG=$(aws elbv2 describe-target-groups --names "$PREFIX-tg" --query 'TargetGroups[0].TargetGroupArn' --output text)
  ALBARN=$(aws elbv2 describe-load-balancers --names "$PREFIX-alb" --query 'LoadBalancers[0].LoadBalancerArn' --output text)
  LABEL="${ALBARN#*loadbalancer/}/targetgroup/${TG#*targetgroup/}"
  aws autoscaling put-scaling-policy --auto-scaling-group-name "$PREFIX-asg" --policy-name stocktrack-request-tracking --policy-type TargetTrackingScaling --target-tracking-configuration "{\"PredefinedMetricSpecification\":{\"PredefinedMetricType\":\"ALBRequestCountPerTarget\",\"ResourceLabel\":\"$LABEL\"},\"TargetValue\":60}" --output json
  aws cloudformation describe-stacks --stack-name "$COMPUTE" --query 'Stacks[0].Outputs' --output table
else
  echo "Usage: $0 data | compute APPROVED_CIDR" >&2; exit 2
fi
