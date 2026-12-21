#!/usr/bin/env bash
# Removes only disposable compute resources, retains the data stack.
set -euo pipefail
export AWS_PAGER='' AWS_DEFAULT_REGION=us-east-1
aws cloudformation delete-stack --stack-name stocktrack-g30-compute
aws cloudformation wait stack-delete-complete --stack-name stocktrack-g30-compute
echo "StockTrack compute stack removed. Data, images and release remain."
