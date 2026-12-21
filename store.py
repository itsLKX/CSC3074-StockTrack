"""AWS persistence layer. All durable state is shared across instances."""
import os, time, hashlib
from decimal import Decimal
import boto3
from boto3.dynamodb.conditions import Key
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

class Conflict(Exception): pass
class Missing(Exception): pass
class InsufficientStock(Exception): pass

class Store:
    def __init__(self):
        self.prefix = os.environ.get("TABLE_PREFIX", "stocktrack-g30")
        self.bucket = os.environ["BUCKET"]
        self.ddb = boto3.resource("dynamodb")
        self.s3 = boto3.client("s3")
        self.products = self.ddb.Table(self.prefix+"-Products")
        self.movements = self.ddb.Table(self.prefix+"-Movements")
        self.users = self.ddb.Table(self.prefix+"-Users")
        self.sessions = self.ddb.Table(self.prefix+"-Sessions")
        self.serialize = TypeSerializer().serialize

    @staticmethod
    def get(table, key):
        return table.get_item(Key=key, ConsistentRead=True).get("Item")

    def user(self, name): return self.get(self.users, {"username":name})
    def session(self, token_hash): return self.get(self.sessions, {"tokenHash":token_hash})
    def new_session(self, item): self.sessions.put_item(Item=item)
    def logout(self, token_hash): self.sessions.delete_item(Key={"tokenHash":token_hash})
    def login_allowed(self, key):
        window = int(time.time())//300
        h = hashlib.sha256((key+str(window)).encode()).hexdigest()
        result = self.sessions.update_item(
            Key={"tokenHash":"rate:"+h},
            UpdateExpression="SET expiresAt = :e ADD attempts :one",
            ExpressionAttributeValues={":e":(window+2)*300,":one":1},
            ReturnValues="UPDATED_NEW")
        return result["Attributes"]["attempts"] <= 12

    def product(self, sku): return self.get(self.products, {"sku":sku})
    def catalogue(self):
        kwargs={"ConsistentRead":True}
        while True:
            page=self.products.scan(**kwargs)
            yield from page["Items"]
            if not page.get("LastEvaluatedKey"): break
            kwargs["ExclusiveStartKey"]=page["LastEvaluatedKey"]

    def history(self, sku):
        kwargs={"KeyConditionExpression":Key("sku").eq(sku),"ConsistentRead":True}
        records=[]
        while True:
            result=self.movements.query(**kwargs)
            records.extend(result["Items"])
            if not result.get("LastEvaluatedKey"):break
            kwargs["ExclusiveStartKey"]=result["LastEvaluatedKey"]
        return sorted(records,key=lambda d:d["createdAt"],reverse=True)[:100]

    def create(self, item):
        try: self.products.put_item(Item=item,ConditionExpression="attribute_not_exists(sku)")
        except ClientError as e:
            if e.response["Error"]["Code"]=="ConditionalCheckFailedException":raise Conflict("SKU already exists.")
            raise

    def edit(self, sku, name, category, reorder, image, version, now):
        expr="SET #n=:n, category=:c, reorderLevel=:r, updatedAt=:t, version=version+:one"
        vals={":n":name,":c":category,":r":reorder,":t":now,":one":1,":v":version}
        if image:
            expr+=", imageKey=:i"
            vals[":i"]=image
        try:
            self.products.update_item(Key={"sku":sku},UpdateExpression=expr,
                ExpressionAttributeNames={"#n":"name"},ExpressionAttributeValues=vals,
                ConditionExpression="attribute_exists(sku) AND version=:v")
        except ClientError as e:
            if e.response["Error"]["Code"]=="ConditionalCheckFailedException":raise Conflict("Product changed. Reload and try again.")
            raise

    def put_image(self, key, data, mimetype):
        self.s3.put_object(Bucket=self.bucket,Key=key,Body=data,ContentType=mimetype,ServerSideEncryption="AES256")
    def remove_image(self,key): self.s3.delete_object(Bucket=self.bucket,Key=key)
    def image(self,key): return self.s3.get_object(Bucket=self.bucket,Key=key)

    def movement(self, sku, mid, kind, amount, actor, now):
        prior=self.get(self.movements,{"sku":sku,"movementId":mid})
        if prior:
            if (prior["type"],prior["amount"],prior["actor"])!=(kind,amount,actor):
                raise Conflict("Movement ID already used.")
            return prior["resultingQty"], True
        item=self.product(sku)
        if not item: raise Missing()
        quantity=int(item["quantity"])+(amount if kind=="IN" else -amount)
        if quantity<0: raise InsufficientStock("Not enough stock.")
        if quantity>1000000000: raise Conflict("Maximum quantity exceeded.")
        record={"sku":sku,"movementId":mid,"type":kind,"amount":amount,"actor":actor,
            "createdAt":now,"resultingQty":quantity}
        encode=lambda d:{k:self.serialize(v) for k,v in d.items()}
        try:
            boto3.client("dynamodb").transact_write_items(TransactItems=[
              {"Update":{"TableName":self.products.name,"Key":encode({"sku":sku}),
                "UpdateExpression":"SET quantity=:q, updatedAt=:t, version=version+:one",
                "ConditionExpression":"attribute_exists(sku) AND version=:v AND quantity=:old",
                "ExpressionAttributeValues":encode({":q":quantity,":t":now,":one":1,":v":item["version"],":old":item["quantity"]})}},
              {"Put":{"TableName":self.movements.name,"Item":encode(record),
                "ConditionExpression":"attribute_not_exists(movementId)"}}])
        except ClientError as e:
            if e.response["Error"]["Code"] in ("TransactionCanceledException","TransactionConflictException"):
                retry=self.get(self.movements,{"sku":sku,"movementId":mid})
                if retry and (retry["type"],retry["amount"],retry["actor"])==(kind,amount,actor):
                    return retry["resultingQty"],True
                raise Conflict("Stock changed during this request. Reload and retry.")
            raise
        return quantity,False
