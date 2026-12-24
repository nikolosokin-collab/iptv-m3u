# -*- coding: utf-8 -*-
"""Обёртка для GitHub Actions: находит бесплатный российский HTTP-прокси,
проверяет через него API mediavitrina (и, если повезёт, Rutube), пересобирает
плейлист через этот прокси. Прокси используется ТОЛЬКО для запросов токенов
(mediavitrina/Rutube), проверка статических ссылок идёт напрямую.
Если ни один прокси не подошёл — пересобирает напрямую (прежние ссылки сохраняются)."""
import json
import os
import random
import re
import ssl
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import build_playlist  # noqa: E402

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


def direct_fetch(url, timeout=20):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with opener.open(req, timeout=timeout) as r:
        return r.read(4000000).decode("utf-8", "replace")


def proxy_fetch(proxy, url, headers=None, timeout=8):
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
                for d in json.loads(body).get("data", []):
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
        print(f"source {url[:55]}... -> +{len(out)-n0} (total {len(out)})", flush=True)
    return out


def test_proxy(proxy):
    res = {"proxy": proxy, "mv": False, "rt": False}
    try:
        st, body = proxy_fetch(proxy, MV_TEST, {"Referer": "https://player.mediavitrina.ru/", "Origin": "https://player.mediavitrina.ru"})
        if st == 200 and '"hls"' in body and "georestrictions" not in body:
            res["mv"] = True
    except Exception:
        return res
    if res["mv"]:
        try:
            st, body = proxy_fetch(proxy, RT_TEST)
            if st == 200 and "m3u8" in body:
                res["rt"] = True
        except Exception:
            pass
    return res


def main():
    t0 = time.time()
    cands = get_candidates()
    print(f"RU proxy candidates: {len(cands)}", flush=True)
    random.shuffle(cands)
    working = []
    batch_size = 24
    for i in range(0, len(cands), batch_size):
        batch = cands[i:i + batch_size]
        with ThreadPoolExecutor(max_workers=batch_size) as ex:
            for r in ex.map(test_proxy, batch):
                if r["mv"]:
                    working.append(r)
                    print(f"  proxy ok: {r['proxy']} (Rutube: {r['rt']})", flush=True)
        both = [r for r in working if r["rt"]]
        if (len(both) >= 1 and len(working) >= 2) or time.time() - t0 > 100:
            break
    both = [r for r in working if r["rt"]]
    only_mv = [r for r in working if not r["rt"]]
    order = [r["proxy"] for r in both + only_mv]
    print(f"proxy test done in {time.time()-t0:.0f}s: working={len(working)}, with Rutube={len(both)}", flush=True)

    good = None
    for cand in order[:4]:
        build_playlist.PROXY = cand
        print("checking all mediavitrina channels via", cand, flush=True)
        ok = True
        for key in build_playlist.MV:
            try:
                u = build_playlist.mv_url(key)
                if "georestrictions" in u:
                    ok = False
                    break
            except Exception as e:
                print("   fail", key, str(e)[:70], flush=True)
                ok = False
                break
        if ok:
            good = cand
            break
    if good:
        build_playlist.PROXY = good
        print("USING RU PROXY:", good, flush=True)
    else:
        build_playlist.PROXY = None
        print("NO PROXY PASSED ALL MEDIAVITRINA CHANNELS — direct build, old links kept", flush=True)

    msgs = build_playlist.build()
    print("\n".join(msgs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
