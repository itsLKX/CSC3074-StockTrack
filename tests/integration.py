"""Run from repository root with AWS credentials & BUCKET. Uses real S3 and DynamoDB.
Tests Flask request handling in-process, NOT deployed EC2/ALB.
Creates unique, synthetic demo SKUs; never deletes real data.
"""
import io, os, sys, re, time, uuid, concurrent.futures
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
import boto3
from botocore.client import Config
from botocore import UNSIGNED
from botocore.exceptions import ClientError
from app import create_app
from store import Store

accounts={}
for line in Path("demo-accounts.txt").read_text().splitlines():
    if ": " in line:
        name,pwd=line.split(": ",1)
        accounts[name]=pwd
assert set(accounts)>={"demo-admin","demo-staff"}
db=Store()
app=create_app(db)
app.testing=True
def csrf(page):
    match=re.search(rb'name="csrf" value="([^"]+)"',page.data)
    assert match,"CSRF not found"
    return match.group(1).decode()
def login(client,name):
    res=client.get("/login")
    return client.post("/login",data={"username":name,"password":accounts[name],"csrf":csrf(res)})
def check(label, condition, detail=""):
    print(("PASS" if condition else "FAIL"),label,detail,flush=True)
    assert condition,label

print("UTC",datetime.now(timezone.utc).isoformat(),"Test mode: Flask in process, live AWS data services")
admin=app.test_client()
staff=app.test_client()
check("health endpoint",admin.get("/health").status_code==200)
check("anonymous access redirected",admin.get("/products").status_code==303)
check("admin login",login(admin,"demo-admin").status_code==303)
check("staff login",login(staff,"demo-staff").status_code==303)
admin_csrf=csrf(admin.get("/products"))
staff_csrf=csrf(staff.get("/products"))
sku="DEMO-"+uuid.uuid4().hex[:8].upper()
image=Image.new("RGB",(160,100),(34,98,120))
# Deliberate synthetic test image
buf=io.BytesIO();image.save(buf,"PNG");data=buf.getvalue()
result=admin.post("/products",data={"csrf":admin_csrf,"sku":sku,"name":"Demo storage bin","category":"Warehouse","reorderLevel":"3","image":(io.BytesIO(data),"sample.png")})
check("create SKU and upload image",result.status_code==303,f"{sku} status {result.status_code}")
item=db.product(sku)
check("DynamoDB item exists",item and item["quantity"]==0)
check("image API returns same bytes",admin.get(f"/products/{sku}/image").data==data)
check("staff catalogue create denied",staff.post("/products",data={"csrf":staff_csrf}).status_code==403)
check("missing CSRF denied",admin.post("/products",data={"sku":"BAD"}).status_code==403)
check("invalid image rejected",admin.post("/products",data={"csrf":admin_csrf,"sku":sku+"-BAD","name":"Bad","category":"Test","reorderLevel":"3","image":(io.BytesIO(b"not an image"),"bad.png")}).status_code==400)
check("invalid image no DB write",db.product(sku+"-BAD") is None)
try:
    boto3.client("s3",config=Config(signature_version=UNSIGNED)).get_object(Bucket=db.bucket,Key=item["imageKey"])
    unsigned_denied=False
except ClientError as e:
    unsigned_denied=e.response["ResponseMetadata"]["HTTPStatusCode"]==403
check("unsigned S3 object access denied",unsigned_denied)
mid=str(uuid.uuid4())
def movement(c,csrf_token,kind,amount,moveid):
    return c.post(f"/products/{sku}/movement",data={"csrf":csrf_token,"type":kind,"amount":str(amount),"movementId":moveid}).status_code
check("stock-in 10",movement(staff,staff_csrf,"IN",10,mid)==303)
check("replay same movement",movement(staff,staff_csrf,"IN",10,mid)==303 and db.product(sku)["quantity"]==10)
# Two independent clients use separate authenticated sessions, both request 8.
def attempt(_):
    client=app.test_client()
    assert login(client,"demo-staff").status_code==303
    return movement(client,csrf(client.get("/products")),"OUT",8,str(uuid.uuid4()))
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    statuses=list(pool.map(attempt,range(2)))
check("concurrent stock-out",sorted(statuses)==[303,409],str(statuses))
check("final consistent quantity",db.product(sku)["quantity"]==2)
check("transaction movement history",len(db.history(sku))==2,"2 committed movements")
check("negative stock rejected",movement(staff,staff_csrf,"OUT",3,str(uuid.uuid4()))==409)
check("staff sees shared DB",b"Demo storage bin" in staff.get("/products").data)
check("admin logout",admin.post("/logout",data={"csrf":admin_csrf}).status_code==303 and admin.get("/products").status_code==303)
check("bucket public access block",all(db.s3.get_public_access_block(Bucket=db.bucket)["PublicAccessBlockConfiguration"].values()))
check("bucket versioning",db.s3.get_bucket_versioning(Bucket=db.bucket)["Status"]=="Enabled")
check("object encryption",db.s3.head_object(Bucket=db.bucket,Key=item["imageKey"])["ServerSideEncryption"]=="AES256")
check("PITR enabled",all(db.ddb.meta.client.describe_continuous_backups(TableName=t.name)["ContinuousBackupsDescription"]["PointInTimeRecoveryDescription"]["PointInTimeRecoveryStatus"]=="ENABLED" for t in (db.products,db.movements,db.users)))
print("SKU",sku,"S3 key",item["imageKey"])
print("All 24 checks completed; EC2/ALB/ASG not included in this run.")
