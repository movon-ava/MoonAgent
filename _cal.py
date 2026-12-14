import os, httpx, time, uuid, sys
T = os.environ["ACCT_URL"]
c = httpx.Client(timeout=20, trust_env=False, verify=False, limits=httpx.Limits(max_keepalive_connections=1, max_connections=2))
tag = uuid.uuid4().hex[:6]
email = f"cal{tag}@account.local"
r = c.post(f"{T}/register", data={"email": email, "password": "Cal12345!"})
print("register", r.status_code, email, flush=True)
print("forgot", c.post(f"{T}/forgot", data={"email": email}).status_code, flush=True)
t0 = time.time()
found = None
for i in range(10000):
    code = str(i).zfill(4)
    try:
        r = c.post(f"{T}/reset", data={"email": email, "code": code, "password": "New12345!"})
    except Exception:
        time.sleep(1); continue
    if r.status_code == 200:
        found = code
        break
    if i % 1000 == 999:
        print(f"{i+1} in {time.time()-t0:.0f}s", flush=True)
print("FOUND4:", found, flush=True)
if found:
    l = c.post(f"{T}/login", data={"email": email, "password": "New12345!"})
    print("login with new pw:", l.status_code, flush=True)
