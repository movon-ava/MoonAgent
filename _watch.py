import httpx, time
T = "https://80-fb410b6d-7de5-4d52-a771-ecb3f92400e5.challenge.ctfplus.cn"
P = "https://geek2026.play.ctfplus.cn/"
for i in range(80):
    ok_t = ok_p = False
    try:
        ok_t = httpx.get(T + "/", timeout=10, trust_env=False, verify=False).status_code < 500
    except Exception:
        pass
    try:
        ok_p = httpx.get(P, timeout=10, trust_env=False, verify=False).status_code < 500
    except Exception:
        pass
    print(f"{time.strftime('%H:%M:%S')} target={'UP' if ok_t else 'down'} platform={'UP' if ok_p else 'down'}", flush=True)
    if ok_t and ok_p:
        print("BOTH UP", flush=True)
        break
    time.sleep(30)
