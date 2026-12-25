# -*- coding: utf-8 -*-
"""Обёртка для GitHub Actions: бесплатные российские HTTP-прокси.

1. Скачивает свежие списки RU-прокси (proxyscrape, proxy-list.download,
   proxifly RU, geonode) + добавляет несколько ранее рабочих «запасных».
2. Проверяет прокси запросом к API mediavitrina (и Rutube).
3. Для каждого токен-канала (6 mediavitrina + 5 Rutube) пытается получить
   свежую ссылку через рабочие прокси по очереди (если один прокси «моргнул» —
   пробует следующий). Прокси используются ТОЛЬКО для API токенов.
4. Пересобирает плейлист; если канал не удалось обновить — остаётся прежняя
   ссылка (build_playlist.py)."""
import json
import os
import random
import re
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

# Ранее проверенные рабочие RU-прокси (могут уже не работать — просто пробуем первыми)
SEED_PROXIES = [
    "85.175.232.22:7999", "81.23.179.135:3128", "188.235.21.247:8080",
    "195.190.107.62:3389", "91.203.242.66:222", "87.76.1.80:8080",
    "109.195.39.103:7522", "5.17.10.172:8080",
]

# tvg-id -> ключ в build_playlist.MV / build_playlist.RT
MV_BY_TVG = {
    "Channel5.ru": "5tv", "STS.ru": "sts", "RENTV.ru": "rentv",
    "Domashniy.ru": "dom", "Carousel.ru": "karusel", "Che.ru": "che",
    "TVCentr.ru": "tvc",
}
RT_BY_TVG = {
    "TNT.ru": "tnt", "Friday.ru": "friday", "TV3.ru": "tv3",
    "Subbota.ru": "subbota", "TNT4.ru": "tnt4",
}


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
    out = list(SEED_PROXIES)
    seen = set(out)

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


def resolve_via_proxies(proxies, kind, key, deadline):
    """Пытается получить ссылку для канала через прокси по очереди (2 круга)."""
    for rnd in range(2):
        for cand in proxies:
            if time.time() > deadline:
                return None
            build_playlist.PROXY = cand
            try:
                if kind == "mv":
                    u = build_playlist.mv_url(key)
                    if "georestrictions" in u:
                        continue
                    return u
                elif kind == "rt":
                    return build_playlist.rt_url(key)
                else:
                    return build_playlist.otr_url()
            except Exception:
                continue
    return None


def main():
    t0 = time.time()
    cands = get_candidates()
    print(f"RU proxy candidates: {len(cands)}", flush=True)
    # сначала seed-прокси, потом перемешанные свежие
    head = cands[:len(SEED_PROXIES)]
    tail = cands[len(SEED_PROXIES):]
    random.shuffle(tail)
    cands = head + tail

    working = []
    tested = 0
    batch_size = 24
    for i in range(0, len(cands), batch_size):
        batch = cands[i:i + batch_size]
        tested += len(batch)
        with ThreadPoolExecutor(max_workers=batch_size) as ex:
            for r in ex.map(test_proxy, batch):
                if r["mv"]:
                    working.append(r)
                    print(f"  proxy ok: {r['proxy']} (Rutube: {r['rt']})", flush=True)
        both = [r for r in working if r["rt"]]
        if (len(working) >= 4 and len(both) >= 1) or time.time() - t0 > 110 or tested >= 120:
            break
    both = [r for r in working if r["rt"]]
    only_mv = [r for r in working if not r["rt"]]
    order = [r["proxy"] for r in both + only_mv]
    print(f"proxy test done in {time.time()-t0:.0f}s (tested {tested}): working={len(working)}, with Rutube={len(both)}", flush=True)

    resolved = {}
    if order:
        # mediavitrina (7 каналов) НЕ обновляем через прокси: токены, выданные
        # на IP прокси, не работают с IP пользователя (409 Conflict). Их
        # обновляет локальный скрипт update_and_push.py с российского IP ПК,
        # а здесь просто сохраняем прежние ссылки из текущего плейлиста.
        old = build_playlist.read_existing(build_playlist.M3U)
        for tvg_id in MV_BY_TVG:
            if old.get(tvg_id):
                resolved[tvg_id] = old[tvg_id]
        print("  mediavitrina: keep previous URLs (refreshed locally from RU IP)", flush=True)
        # 5 каналов Rutube (их токены живут до 2036, но если получится — обновим)
        for tvg_id, key in RT_BY_TVG.items():
            deadline = t0 + 720
            u = resolve_via_proxies(order, "rt", key, deadline)
            if u:
                resolved[tvg_id] = u
                print(f"  resolved {tvg_id} via proxy (Rutube)", flush=True)
        # ОТР (webcaster, токен ~12 ч)
        deadline = t0 + 780
        u = resolve_via_proxies(order, "otr", "", deadline)
        if u:
            resolved["OTR.ru"] = u
            print("  resolved OTR.ru via proxy", flush=True)
        else:
            print("  OTR.ru: прокси не сработали, попробуем напрямую при сборке", flush=True)
    build_playlist.PROXY = None
    msgs = build_playlist.build(resolved=resolved)
    print("\n".join(msgs))
    print(f"resolved via proxies: {len(resolved)}/12, total {time.time()-t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
