"""Create random temporary passwords, optionally reset existing demo accounts."""
import argparse, os, secrets
import boto3
from werkzeug.security import generate_password_hash
from botocore.exceptions import ClientError
parser=argparse.ArgumentParser()
parser.add_argument("--prefix",default="stocktrack-g30")
parser.add_argument("--reset",action="store_true")
args=parser.parse_args()
table=boto3.resource("dynamodb").Table(args.prefix+"-Users")
for name,role in [("demo-admin","ADMIN"),("demo-staff","STAFF")]:
    pwd=secrets.token_urlsafe(16)
    item=dict(username=name,passwordHash=generate_password_hash(pwd),role=role,active=True)
    try:
        if args.reset:table.put_item(Item=item)
        else:table.put_item(Item=item,ConditionExpression="attribute_not_exists(username)")
        print(f"{name}: {pwd}")
    except ClientError as e:
        if e.response["Error"]["Code"]=="ConditionalCheckFailedException":print(f"{name}: already exists; use --reset intentionally.")
        else:raise
