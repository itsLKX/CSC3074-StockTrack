"""Test an actual ALB endpoint with an authenticated session, measure request distribution and latency.
Run from CloudShell after compute deployment; approved HTTP demo CIDR only.
"""
import argparse, concurrent.futures, http.cookiejar, re, statistics, time, urllib.parse, urllib.request
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
p=argparse.ArgumentParser()
p.add_argument("url")
p.add_argument("--requests",type=int,default=100)
p.add_argument("--workers",type=int,default=10)
args=p.parse_args()
assert 1<=args.workers<=20 and 1<=args.requests<=600
url=args.url.rstrip("/")
if not url.startswith(("http://","https://")):raise SystemExit("Provide the ALB URL")
credentials=dict(line.split(": ",1) for line in Path("demo-accounts.txt").read_text().splitlines() if ": " in line)
jar=http.cookiejar.CookieJar()
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
with opener.open(url+"/login",timeout=10) as res:
    html=res.read()
csrf=re.search(rb'name="csrf" value="([^"]+)"',html).group(1).decode()
body=urllib.parse.urlencode(dict(csrf=csrf,username="demo-staff",password=credentials["demo-staff"])).encode()
with opener.open(url+"/login",data=body,timeout=10) as res:
    assert res.status==200 and b"Product catalogue" in res.read()
cookie="; ".join(f"{c.name}={c.value}" for c in jar)
def fetch(i):
    start=time.perf_counter()
    try:
        req=urllib.request.Request(url+"/products",headers={"Cookie":cookie})
        with urllib.request.urlopen(req,timeout=10) as response:
            ok=response.status==200 and b"Product catalogue" in response.read()
            return ok, time.perf_counter()-start, response.headers.get("X-StockTrack-Instance","unknown")
    except Exception as err:
        return False,time.perf_counter()-start,type(err).__name__
print("UTC",datetime.now(timezone.utc).isoformat(),"Remote ALB catalogue test",args.requests,"requests",args.workers,"workers",flush=True)
with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
    rows=list(pool.map(fetch,range(args.requests)))
ok=[r for r in rows if r[0]]
print("Success",len(ok),"Errors",len(rows)-len(ok),"Error rate",round(100*(len(rows)-len(ok))/len(rows),2),"%")
print("Successful responses by instance:",dict(Counter(r[2] for r in ok)))
if ok:
    times=sorted(r[1] for r in ok); p95=times[min(len(times)-1,__import__("math").ceil(.95*len(times))-1)]
    print("Median seconds",round(statistics.median(times),3),"P95 seconds",round(p95,3))
    print("Performance target", "PASS" if p95<=2 and (len(rows)-len(ok))/len(rows)<.01 else "FAIL")
print("Distribution test", "PASS" if len(set(r[2] for r in ok))>=2 else "NOT VERIFIED")
