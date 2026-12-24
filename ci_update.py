# -*- coding: utf-8 -*-
"""Обёртка для GitHub Actions: находит бесплатный российский HTTP-прокси,
проверяет через него mediavitrina и Rutube и пересобирает плейлист через этот прокси.
Если ни один прокси не сработал — пересобирает напрямую (прежние ссылки сохраняются)."""
import json
import os
import random
import re
import ssl
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import build_playlist  # noqa: E402

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

MV_TEST = ("https://media.mediavitrina.ru/balancer/v3/ctc/ctc/streams.json"
           "?application_id=ctcmedia_web&player_referer_hostname=player.mediavitrina.ru"
           "&egress_version_id=18785895")
RT_TEST = "https://rutube.ru/api/play/options/310744c10a5809da38aa445c952976da/?format=json"

SOURCES = [
    "https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&country=ru&protocol=http&timeout=10000&proxy_format=protocolipport&format=text",
    "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&country=ru&timeout=10000&proxytype=http",
    "https://www.proxy-list.download/api/v1/get?type=http&country=RU",
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/countries/RU/data.txt",
    "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/countries/RU/data.txt",
    "https://proxylist.geonode.com/api/proxy-list?limit=200&page=1&sort_by=lastChecked&sort_type=desc&country=RU&protocols=http%2Chttps",
]


def direct_fetch(url, timeout=25):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with opener.open(req, timeout=timeout) as r:
        return r.read(4000000).decode("utf-8", "replace")


def proxy_fetch(proxy, url, headers=None, timeout=9):
    ph = "http://" + proxy
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": ph, "https": ph}))
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with opener.open(req, timeout=timeout) as r:
        return r.status, r.read(200000).decode("utf-8", "replace")


def get_candidates():
    out = []
    seen = set()

    def add(p):
        if p not in seen:
            seen.add(p)
            out.append(p)

    for url in SOURCES:
        try:
            body = direct_fetch(url)
        except Exception as e:
            print("source error:", url[:70], e, flush=True)
            continue
        n0 = len(out)
        if "geonode" in url:
            try:
                js = json.loads(body)
                for d in js.get("data", []):
                    add(d["ip"] + ":" + str(d["port"]))
            except Exception as e:
                print("geonode parse error:", e)
        elif "proxifly" in url:
            for line in body.splitlines():
                line = line.strip()
                m = re.match(r'(https?)://(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})', line)
                if m:
                    add(m.group(2))
                elif re.match(r'^\d{1,3}(?:\.\d{1,3}){3}:\d{2,5}$', line):
                    add(line)
        else:
            for p in re.findall(r'(?:https?://)?(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})', body):
                add(p)
        print(f"source {url[:60]}... -> +{len(out)-n0} (total {len(out)})", flush=True)
    return out


def test_proxy(proxy):
    res = {"proxy": proxy, "mv": False, "rt": False}
    try:
        st, body = proxy_fetch(proxy, MV_TEST, {"Referer": "https://player.mediavitrina.ru/", "Origin": "https://player.mediavitrina.ru"})
        if st == 200 and '"hls"' in body and "georestrictions" not in body:
            res["mv"] = True
    except Exception as e:
        res["mv_err"] = str(e)[:50]
        return res
    if res["mv"]:
        try:
            st, body = proxy_fetch(proxy, RT_TEST)
            if st == 200 and "m3u8" in body:
                res["rt"] = True
        except Exception as e:
            res["rt_err"] = str(e)[:50]
    return res


def main():
    t0 = time.time()
    cands = get_candidates()
    print(f"RU proxy candidates: {len(cands)}", flush=True)
    random.shuffle(cands)
    found_both = []
    found_mv = []
    with ThreadPoolExecutor(max_workers=30) as ex:
        futs = [ex.submit(test_proxy, p) for p in cands]
        for f in as_completed(futs):
            r = f.result()
            if r["mv"]:
                found_mv.append(r)
                print(f"  MV works via {r['proxy']} (RT: {r['rt']})", flush=True)
                if r["rt"]:
                    found_both.append(r)
            if time.time() - t0 > 150:
                break
    chosen = None
    if found_both:
        chosen = found_both[0]["proxy"]
    elif found_mv:
        chosen = found_mv[0]["proxy"]
    if chosen:
        print(f"CHOSEN RU PROXY: {chosen} (mv={len(found_mv)}, both={len(found_both)}, {time.time()-t0:.0f}s)", flush=True)
        os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = "http://" + chosen
        os.environ["HTTPS_PROXY"] = os.environ["https_proxy"] = "http://" + chosen
    else:
        print(f"NO WORKING RU PROXY FOUND ({time.time()-t0:.0f}s) — rebuilding directly, old links kept", flush=True)
    msgs = build_playlist.build()
    print("\n".join(msgs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
