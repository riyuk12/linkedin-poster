#!/usr/bin/env bash
# Deploy the build in .aws-sam/build. Needs ROLE_ARN, AWS_REGION and a signed-in AWS session.
# The logs of this repository are public, and `sam deploy` prints the AWS account, bucket names and the page
# address. So its output is never shown. After a failure this prints only words that say what failed.
set -euo pipefail

if ! [[ "${ROLE_ARN:-}" =~ ^arn:aws:iam::([0-9]{12}):role/ ]]; then
  echo "The secret AWS_DEPLOY_ROLE_ARN is missing or is not a role. See step 10 in docs/SETUP.md."
  exit 1
fi
account="${BASH_REMATCH[1]}"

# No --template-file here: with it, SAM looks for samconfig.toml next to that file and misses ours.
# Without it, SAM uses .aws-sam/build/template.yaml and the samconfig.toml in this folder.
if output="$(sam deploy \
  --region "$AWS_REGION" \
  --s3-bucket "linkedin-poster-artifacts-$account-$AWS_REGION" \
  --role-arn "arn:aws:iam::$account:role/linkedin-poster-cloudformation" 2>&1)"; then
  echo "Deployed."
  exit 0
fi

echo "Deploy failed. This log is public, so the details are only in AWS:"
echo "CloudFormation > Stacks > linkedin-poster > Events. The first red line has the reason."
# Only error codes, and types and names from our own template. No pattern here can match an address, an ARN or a bucket.
grep -oE '\([A-Za-z]{3,60}\) when calling the [A-Za-z]{3,60} operation' <<< "$output" | sort -u || true
grep -oE '(CREATE|UPDATE|DELETE)_FAILED +AWS(::[A-Za-z0-9]+){2} +[A-Za-z]+' <<< "$output" | sort -u || true
exit 1
