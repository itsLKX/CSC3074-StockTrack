"""StockTrack web app. No AWS credentials are stored in the application."""
import os, re, io, time, hmac, hashlib, secrets, socket, uuid, logging
from datetime import datetime, timezone
from functools import wraps
from flask import Flask, abort, request, redirect, render_template, url_for, g, make_response, send_file
from werkzeug.security import check_password_hash, generate_password_hash
from PIL import Image, UnidentifiedImageError
from botocore.exceptions import ClientError
from store import Store, Conflict, Missing, InsufficientStock

SKU=re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,39}$")
USERNAME=re.compile(r"^[a-z0-9._-]{1,32}$")
MAX_IMAGE=2*1024*1024
Image.MAX_IMAGE_PIXELS=12_000_000
DUMMY_HASH=generate_password_hash(secrets.token_hex(20))
COOKIE="stocktrack_session"
def token_hash(t): return hashlib.sha256(t.encode()).hexdigest()
def utc(): return datetime.now(timezone.utc).isoformat(timespec="seconds")
def safe_int(value, minimum=0, maximum=1000000):
    try: n=int(value)
    except (ValueError,TypeError): raise ValueError("Enter a whole number.")
    if not minimum<=n<=maximum: raise ValueError(f"Enter a number from {minimum} to {maximum}.")
    return n

def create_app(backend=None):
    app=Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=MAX_IMAGE+256*1024)
    app.logger.setLevel(logging.INFO)
    db=backend or Store()
    secure=os.environ.get("COOKIE_SECURE","0")=="1"

    @app.before_request
    def identify():
        g.user=None; g.session=None; g.token=None
        if request.endpoint in ("health","static"): return
        t=request.cookies.get(COOKIE,"")
        if t and len(t)<=128:
            s=db.session(token_hash(t))
            if s and int(s["expiresAt"])>time.time():
                u=db.user(s["username"])
                if u and u.get("active"):
                    g.user=u; g.session=s; g.token=t

    @app.after_request
    def headers(response):
        response.headers["X-StockTrack-Instance"]=socket.gethostname()
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["Content-Security-Policy"]="default-src 'self'; img-src 'self'; style-src 'self'; frame-ancestors 'none'; form-action 'self'"
        if request.endpoint!="static":response.headers["Cache-Control"]="no-store"
        return response

    def protected(admin=False):
        def decorate(fn):
            @wraps(fn)
            def inner(*a,**kw):
                if not g.user:return redirect(url_for("login"),303)
                if admin and g.user["role"]!="ADMIN":abort(403)
                if request.method=="POST":
                    if not hmac.compare_digest(request.form.get("csrf",""),g.session["csrfToken"]):abort(403)
                return fn(*a,**kw)
            return inner
        return decorate

    def read_fields():
        n=request.form.get("name","").strip(); c=request.form.get("category","").strip()
        if not 1<=len(n)<=100 or not 1<=len(c)<=50:raise ValueError("Product name (1–100) and category (1–50) are required.")
        return n,c,safe_int(request.form.get("reorderLevel"),0)

    def upload(sku):
        file=request.files.get("image")
        if not file or not file.filename:return None
        data=file.stream.read(MAX_IMAGE+1)
        if not data or len(data)>MAX_IMAGE:raise ValueError("Image must be no larger than 2 MB.")
        try:
            with Image.open(io.BytesIO(data)) as im:
                kind=im.format
                if kind not in ("JPEG","PNG") or im.width*im.height>12_000_000:raise ValueError("Use a JPEG or PNG image (up to 12 megapixels).")
                im.verify()
        except (UnidentifiedImageError,OSError,Image.DecompressionBombError):raise ValueError("Invalid image.")
        ext,mime=("jpg","image/jpeg") if kind=="JPEG" else ("png","image/png")
        key=f"images/{sku}/{uuid.uuid4().hex}.{ext}"
        db.put_image(key,data,mime)
        return key

    def cleanup(key):
        if key:
            try:db.remove_image(key)
            except ClientError:app.logger.exception("Image cleanup failed for %s",key)

    @app.get("/health")
    def health():return {"status":"ok"}

    @app.get("/")
    def home():return redirect(url_for("products" if g.user else "login"),303)

    @app.route("/login",methods=["GET","POST"])
    def login():
        if g.user:return redirect(url_for("products"),303)
        if request.method=="GET":
            nonce=secrets.token_urlsafe(32)
            res=make_response(render_template("login.html",nonce=nonce))
            res.set_cookie("stocktrack_login_csrf",nonce,httponly=True,samesite="Lax",secure=secure,max_age=600)
            return res
        nonce=request.form.get("csrf","")
        if not nonce or not hmac.compare_digest(nonce,request.cookies.get("stocktrack_login_csrf","")):abort(403)
        name=request.form.get("username","").strip().lower()
        password=request.form.get("password","")
        # ALB appends actual client address at the right edge of X-Forwarded-For.
        addr=request.headers.get("X-Forwarded-For",request.remote_addr or "").split(",")[-1].strip()
        if not db.login_allowed("ip:"+addr):return render_template("login.html",nonce=nonce,error="Too many attempts. Please wait five minutes."),429
        u=db.user(name) if USERNAME.fullmatch(name) else None
        if len(password)>256 or not check_password_hash(u["passwordHash"] if u else DUMMY_HASH,password) or not u or not u.get("active"):
            return render_template("login.html",nonce=nonce,error="Invalid username or password."),401
        t=secrets.token_urlsafe(32)
        db.new_session({"tokenHash":token_hash(t),"username":name,"csrfToken":secrets.token_urlsafe(32),"expiresAt":int(time.time())+8*3600})
        res=redirect(url_for("products"),303)
        res.set_cookie(COOKIE,t,httponly=True,samesite="Lax",secure=secure,max_age=8*3600)
        res.delete_cookie("stocktrack_login_csrf")
        return res

    @app.post("/logout")
    @protected()
    def logout():
        db.logout(token_hash(g.token))
        res=redirect(url_for("login"),303);res.delete_cookie(COOKIE);return res

    @app.get("/products")
    @protected()
    def products():
        all_items=sorted(db.catalogue(),key=lambda d:d["sku"])
        q=request.args.get("q","").strip().lower()
        low=request.args.get("low")=="1"
        visible=[r for r in all_items if (not q or any(q in str(r[k]).lower() for k in ("sku","name","category"))) and (not low or r["quantity"]<=r["reorderLevel"])]
        return render_template("products.html",products=visible,total=len(all_items),units=sum(r["quantity"] for r in all_items),low_count=sum(r["quantity"]<=r["reorderLevel"] for r in all_items),q=q,low=low)

    @app.route("/products/new",methods=["GET"])
    @protected(admin=True)
    def new():return render_template("form.html",item=None)

    @app.post("/products")
    @protected(admin=True)
    def create():
        key=None
        try:
            sku=request.form.get("sku","").strip().upper()
            if not SKU.fullmatch(sku):raise ValueError("SKU must be 1–40 letters, digits, hyphens or underscores.")
            name,category,reorder=read_fields()
            key=upload(sku)
            item={"sku":sku,"name":name,"category":category,"quantity":0,"reorderLevel":reorder,"updatedAt":utc(),"version":1}
            if key:item["imageKey"]=key
            db.create(item)
        except (ValueError,Conflict) as e:
            cleanup(key);return render_template("form.html",item=None,error=str(e)),409 if isinstance(e,Conflict) else 400
        except Exception:
            cleanup(key);raise
        return redirect(url_for("detail",sku=sku),303)

    @app.get("/products/<sku>")
    @protected()
    def detail(sku):
        p=db.product(sku)
        if not p:abort(404)
        return render_template("detail.html",item=p,movements=db.history(sku),mid=str(uuid.uuid4()),message=request.args.get("message",""))

    @app.route("/products/<sku>/edit",methods=["GET","POST"])
    @protected(admin=True)
    def edit(sku):
        p=db.product(sku)
        if not p:abort(404)
        if request.method=="GET":return render_template("form.html",item=p)
        key=None
        try:
            name,category,reorder=read_fields()
            version=safe_int(request.form.get("version"),1,1000000000)
            key=upload(sku)
            db.edit(sku,name,category,reorder,key,version,utc())
        except (ValueError,Conflict) as e:
            cleanup(key);return render_template("form.html",item=p,error=str(e)),409 if isinstance(e,Conflict) else 400
        except Exception:cleanup(key);raise
        # Keep previous S3 key for backup/audit; lifecycle ages old noncurrent versions.
        return redirect(url_for("detail",sku=sku),303)

    @app.post("/products/<sku>/movement")
    @protected()
    def move(sku):
        p=db.product(sku)
        if not p:abort(404)
        try:
            kind=request.form.get("type")
            if kind not in ("IN","OUT"):raise ValueError("Choose stock in or stock out.")
            amount=safe_int(request.form.get("amount"),1)
            mid=str(uuid.UUID(request.form.get("movementId","")))
            qty,duplicate=db.movement(sku,mid,kind,amount,g.user["username"],utc())
            return redirect(url_for("detail",sku=sku,message=f"{'Already recorded' if duplicate else 'Movement saved'}. Balance: {qty}"),303)
        except (ValueError,Conflict,InsufficientStock) as e:
            return render_template("detail.html",item=db.product(sku),movements=db.history(sku),mid=str(uuid.uuid4()),error=str(e)),409 if isinstance(e,(Conflict,InsufficientStock)) else 400

    @app.get("/products/<sku>/image")
    @protected()
    def image(sku):
        p=db.product(sku)
        if not p or not p.get("imageKey"):abort(404)
        result=db.image(p["imageKey"])
        if result["ContentLength"]>MAX_IMAGE:abort(404)
        return send_file(io.BytesIO(result["Body"].read()),mimetype=result["ContentType"],max_age=0)

    @app.errorhandler(403)
    def denied(e):return render_template("error.html",code=403,message="You do not have permission for this action."),403
    @app.errorhandler(404)
    def missing(e):return render_template("error.html",code=404,message="This item was not found."),404
    @app.errorhandler(413)
    def oversized(e):return render_template("error.html",code=413,message="Upload exceeds the 2 MB limit."),413
    @app.errorhandler(ClientError)
    def aws_error(e):
        app.logger.exception("AWS request failed: %s",e.response["Error"]["Code"])
        return render_template("error.html",code=503,message="Storage is temporarily unavailable. Please retry."),503
    return app

if __name__=="__main__":create_app().run(port=8000)
