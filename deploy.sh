#!/usr/bin/env bash
# Deploy Stripwatch to your AWS account (Free Tier) in one command.
# Run in AWS CloudShell (already has the AWS CLI, Python and credentials):
#   git clone <this repo> && cd <repo> && ./deploy.sh you@example.com
# The optional email is the sender for alert emails (Amazon SES will email it a confirmation link).
set -euo pipefail
cd "$(dirname "$0")"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-ap-south-1}}"
STACK="${STACK_NAME:-stripwatch}"
ALERT_FROM="${1:-}"
export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"

say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
say "Account $ACCOUNT, region $REGION, stack $STACK"

say "Packaging the backend (pure-Python PDF reader vendored in)"
python3 -m pip install --quiet --disable-pip-version-check --no-deps --upgrade --target backend "pypdf==6.17.0"

ART="stripwatch-artifacts-$ACCOUNT-$REGION"
aws s3api head-bucket --bucket "$ART" 2>/dev/null || {
  if [ "$REGION" = "us-east-1" ]; then aws s3api create-bucket --bucket "$ART" >/dev/null
  else aws s3api create-bucket --bucket "$ART" --create-bucket-configuration LocationConstraint="$REGION" >/dev/null; fi
  aws s3api put-public-access-block --bucket "$ART" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
}

TOKEN_FILE=.selftest-token
[ -f "$TOKEN_FILE" ] || python3 -c "import secrets;print(secrets.token_hex(16))" > "$TOKEN_FILE"
TOKEN=$(cat "$TOKEN_FILE")

deploy() {
  aws cloudformation package --template-file template.yaml --s3-bucket "$ART" --output-template-file .packaged.yaml >/dev/null
  aws cloudformation deploy --template-file .packaged.yaml --stack-name "$STACK" \
    --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND --no-fail-on-empty-changeset \
    --parameter-overrides AlertFrom="$ALERT_FROM" SelftestToken="$TOKEN" SiteUrl="$1"
}
out() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }

say "Deploying the stack (first run takes ~5 minutes: CloudFront)"
EXISTING=$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue" --output text 2>/dev/null || true)
deploy "${EXISTING:-}"
SITE=$(out SiteUrl)
if [ "$SITE" != "${EXISTING:-}" ]; then say "Setting the site URL for alert emails"; deploy "$SITE"; fi

DATA=$(out DataBucketName); WEB=$(out SiteBucketName); DIST=$(out DistributionId); INGEST=$(out IngestFunctionName)

say "Uploading the failed-batch index (built from the regulator's lists)"
if ! aws s3api head-object --bucket "$DATA" --key index/index.json >/dev/null 2>&1; then
  aws s3 cp data/index.json "s3://$DATA/index/index.json" --content-type application/json
  aws s3 cp data/index.meta.json "s3://$DATA/index/meta.json" --content-type application/json
else
  echo "index already present (kept: the daily job keeps it up to date)"
fi

say "Publishing the website"
aws s3 sync frontend/ "s3://$WEB/" --delete --cache-control "public,max-age=300"
aws s3 cp frontend/index.html "s3://$WEB/index.html" --cache-control "no-cache" --content-type "text/html; charset=utf-8"
aws s3 cp frontend/sw.js "s3://$WEB/sw.js" --cache-control "no-cache" --content-type "text/javascript"
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" >/dev/null

if [ -n "$ALERT_FROM" ]; then
  say "Asking Amazon SES to verify $ALERT_FROM (check that inbox and click the link)"
  aws ses verify-email-identity --email-address "$ALERT_FROM" || true
fi

say "Running the first ingest now (checks the regulator's site from Mumbai)"
aws lambda invoke --function-name "$INGEST" --cli-read-timeout 900 --payload '{}' .ingest-out.json >/dev/null && cat .ingest-out.json; echo

say "Self-test of the live site"
for i in 1 2 3 4 5 6 7 8 9 10; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "$SITE/api/stats" || true)
  [ "$code" = "200" ] && break; echo "waiting for CloudFront ($code)..."; sleep 30
done
echo "stats:    $(curl -s "$SITE/api/stats")"
echo "check:    $(curl -s -X POST "$SITE/api/check" -H 'content-type: application/json' -d '{"items":[{"product":"Coldrif Syrup","batch":"SR-13"}]}' | python3 -c 'import json,sys;r=json.load(sys.stdin)["results"][0];print(r["check"]["verdict"], "-", r["check"].get("record",{}).get("product","")[:40])')"
echo "selftest: $(curl -s "$SITE/api/selftest" -H "x-selftest-token: $TOKEN")"
say "Done. Open $SITE"
