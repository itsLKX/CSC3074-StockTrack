"""Exercise deployed EC2 -> S3/DynamoDB through the ALB; no credentials in logs."""
import argparse, concurrent.futures, http.cookiejar, io, re, time, urllib.parse, urllib.request, urllib.error, uuid, os, hashlib
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
from PIL import Image
import boto3
p=argparse.ArgumentParser();p.add_argument("url");args=p.parse_args();url=args.url.rstrip("/")
credentials=dict(l.split(": ",1) for l in Path("demo-accounts.txt").read_text().splitlines() if ": " in l)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None
def req(opener,path,data=None,headers=None):
    if isinstance(data,dict):data=urllib.parse.urlencode(data).encode()
    try:
        with opener.open(urllib.request.Request(url+path,data=data,headers=headers or {}),timeout=15) as r:return r.status,r.read(),r.headers
    except urllib.error.HTTPError as r:return r.code,r.read(),r.headers
def field(body,name):
    return re.search(rb'name="'+name.encode()+rb'" value="([^"]+)"',body).group(1).decode()
def check(name,condition,detail=""):
    print("PASS" if condition else "FAIL",name,detail,flush=True)
    assert condition,name
def login(username):
    jar=http.cookiejar.CookieJar()
    o=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar),NoRedirect())
    code,body,_=req(o,"/login");assert code==200,code
    code,_,h=req(o,"/login",dict(csrf=field(body,"csrf"),username=username,password=credentials[username]))
    assert code==303,code
    code,body,_=req(o,"/products");assert code==200
    return o,field(body,"csrf")
print("UTC",datetime.now(timezone.utc).isoformat(),"actual ALB integration",flush=True)
anon=urllib.request.build_opener(NoRedirect())
check("anonymous redirect",req(anon,"/products")[0]==303)
admin,csrf=login("demo-admin");staff,staff_csrf=login("demo-staff");check("admin and staff login",True)
sku="LIVE-"+uuid.uuid4().hex[:8].upper()
buf=io.BytesIO();Image.new("RGB",(160,100),(40,108,132)).save(buf,format="PNG");img=buf.getvalue()
boundary=uuid.uuid4().hex
chunks=[]
for k,v in dict(csrf=csrf,sku=sku,name="Demo storage bin",category="Warehouse",reorderLevel="3").items():
    chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"sample.png\"\r\nContent-Type: image/png\r\n\r\n".encode()+img+b"\r\n")
chunks.append(f"--{boundary}--\r\n".encode())
status,_,_=req(admin,"/products",b"".join(chunks),{"Content-Type":"multipart/form-data; boundary="+boundary})
check("product and image upload through ALB",status==303,sku)
check("same image bytes through ALB",req(staff,f"/products/{sku}/image")[1]==img)
check("staff cannot add product",req(staff,"/products",dict(csrf=staff_csrf,sku="NOPE"))[0]==403)
mid=str(uuid.uuid4())
def movement(kind,amt,mid):
    return req(staff,f"/products/{sku}/movement",dict(csrf=staff_csrf,type=kind,amount=amt,movementId=mid))[0]
check("stock-in 10",movement("IN",10,mid)==303)
check("duplicate stock movement returns success",movement("IN",10,mid)==303)
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
    codes=list(ex.map(lambda _:movement("OUT",8,str(uuid.uuid4())),range(2)))
check("concurrent stock-out",sorted(codes)==[303,409],str(codes))
ddb=boto3.resource("dynamodb");product=ddb.Table("stocktrack-g30-Products").get_item(Key={"sku":sku},ConsistentRead=True)["Item"]
check("DynamoDB final quantity",product["quantity"]==2)
from boto3.dynamodb.conditions import Key
moves=ddb.Table("stocktrack-g30-Movements").query(KeyConditionExpression=Key("sku").eq(sku),ConsistentRead=True)["Items"]
check("DynamoDB exactly two movements",len(moves)==2)
bucket=Path("release-info.txt").read_text().splitlines()[0]
s3=boto3.client("s3");obj=s3.get_object(Bucket=bucket,Key=product["imageKey"])
check("private S3 object matches upload",obj["Body"].read()==img and obj["ServerSideEncryption"]=="AES256")
print("SKU",sku,"quantity",product["quantity"],"S3 key",product["imageKey"],flush=True)
print("All deployed integration checks completed.",flush=True)
Path("live-sku.txt").write_text(sku+"\n")
