# -*- coding: utf-8 -*-
"""Обёртка для GitHub Actions: бесплатные российские HTTP-прокси.

Прокси нужны только для источников, недоступных с зарубежных IP GitHub:
  - API Rutube: ТНТ, Пятница!, ТВ-3, Суббота!, ТНТ4, Че, Ю (долгоживущие токены);
  - API mediavitrina: Пятый, СТС, РЕН ТВ, Домашний, Карусель (официальные 1080p,
    токен ~5–7 дней);
  - ОТР (webcaster, токен ~12 ч).
Остальные каналы — статические ссылки: они проверяются напрямую в
build_playlist.py (при недоступности остаётся прежняя ссылка из плейлиста).

1. Скачивает свежие списки RU-прокси (proxyscrape, proxy-list.download,
   proxifly RU, geonode) + добавляет несколько ранее рабочих «запасных».
2. Проверяет прокси запросами к API Rutube и API mediavitrina.
3. Через рабочие прокси по очереди получает свежие ссылки Rutube (7 каналов),
   mediavitrina (5 каналов) и ОТР.
4. Пересобирает плейлист; если канал не удалось обновить — остаётся прежняя
   ссылка (build_playlist.py)."""
import json
import os
import random
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import build_playlist  # noqa: E402

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

RT_TEST = ("https://rutube.ru/api/play/options/"
           "310744c10a5809da38aa445c952976da/?format=json")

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
    "109.195.39.103:7522", "5.17.10.172:8080", "185.247.80.10:8090",
    "31.132.151.158:3128", "92.39.129.50:1256", "91.224.77.229:8090",
    "178.207.11.148:3129",
]

# tvg-id -> ключ в build_playlist.RT (долгоживущие токены до ~2036)
RT_BY_TVG = {
    "TNT.ru": "tnt", "Friday.ru": "friday", "TV3.ru": "tv3",
    "Subbota.ru": "subbota", "TNT4.ru": "tnt4",
    "Che.ru": "che", "U.ru": "u",
}

# tvg-id -> ключ в build_playlist.MV (официальные 1080p, токен ~5–7 дней)
MV_BY_TVG = {
    "Channel5.ru": "5tv",
    "STS.ru": "sts",
    "RENTV.ru": "rentv",
    "Domashniy.ru": "dom",
    "Carousel.ru": "karusel",
}
MV_TEST_KEY = "karusel"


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


def _rt_check(proxy):
    try:
        st, body = proxy_fetch(proxy, RT_TEST, timeout=7)
        return st == 200 and "m3u8" in body
    except Exception:
        return False


def _mv_check(proxy):
    try:
        build_playlist.mv_url(MV_TEST_KEY, proxy=proxy)
        return True
    except Exception:
        return False


def test_proxy(proxy):
    """Возвращает (rutube_ok, mediavitrina_ok); проверки идут параллельно."""
    with ThreadPoolExecutor(max_workers=2) as ex:
        fr = ex.submit(_rt_check, proxy)
        fm = ex.submit(_mv_check, proxy)
        return fr.result(), fm.result()


def resolve_via_proxies(proxies, kind, key, deadline, rounds=3):
    """Пытается получить ссылку для канала через прокси по очереди (несколько кругов).
    В первом круге сохраняется порядок (сначала уже проверенные рабочие прокси)."""
    if not proxies:
        return None
    order = list(proxies)
    for rnd in range(rounds):
        if rnd:
            random.shuffle(order)
        for cand in order:
            if time.time() > deadline:
                return None
            try:
                if kind == "rt":
                    return build_playlist.rt_url(key, proxy=cand)
                elif kind == "mv":
                    return build_playlist.mv_url(key, proxy=cand)
                else:
                    return build_playlist.otr_url(proxy=cand)
            except Exception:
                continue
    return None


def main():
    t0 = time.time()
    # Актуальный egress_version_id mediavitrina (иначе API отвечает HTTP 409)
    try:
        ver = build_playlist.refresh_mv_egress()
        print(f"mediavitrina egress_version_id: {ver}", flush=True)
    except Exception as e:
        print(f"mediavitrina egress discovery failed: {e}", flush=True)
    cands = get_candidates()
    print(f"RU proxy candidates: {len(cands)}", flush=True)
    # сначала seed-прокси, потом перемешанные свежие
    head = cands[:len(SEED_PROXIES)]
    tail = cands[len(SEED_PROXIES):]
    random.shuffle(tail)
    cands = head + tail

    working_rt = []
    working_mv = []
    tested = 0
    batch_size = 24
    for i in range(0, len(cands), batch_size):
        batch = cands[i:i + batch_size]
        tested += len(batch)
        with ThreadPoolExecutor(max_workers=batch_size) as ex:
            for proxy, (rt_ok, mv_ok) in zip(batch, ex.map(test_proxy, batch)):
                if rt_ok:
                    working_rt.append(proxy)
                    print(f"  proxy ok (Rutube): {proxy}", flush=True)
                if mv_ok:
                    working_mv.append(proxy)
                    print(f"  proxy ok (mediavitrina): {proxy}", flush=True)
        if ((len(working_rt) >= 4 and len(working_mv) >= 4)
                or time.time() - t0 > 220 or tested >= len(cands)):
            break
    print(f"proxy test done in {time.time()-t0:.0f}s (tested {tested}): "
          f"rutube={len(working_rt)}, mediavitrina={len(working_mv)}", flush=True)

    resolved = {}
    # Rutube (7 каналов; токены долгоживущие) — параллельно, чтобы уложиться в лимит
    if working_rt:
        rt_deadline = min(t0 + 540, time.time() + 150)
        with ThreadPoolExecutor(max_workers=len(RT_BY_TVG)) as ex:
            futs = {
                ex.submit(resolve_via_proxies, working_rt, "rt", key, rt_deadline): (tvg_id, key)
                for tvg_id, key in RT_BY_TVG.items()
            }
            for fut in as_completed(futs):
                tvg_id, key = futs[fut]
                try:
                    u = fut.result()
                except Exception:
                    u = None
                if u:
                    resolved[tvg_id] = u
                    print(f"  resolved {tvg_id} via proxy (Rutube)", flush=True)
                else:
                    print(f"  rutube {tvg_id}: не удалось обновить (останется прежняя/запасная ссылка)", flush=True)
    # mediavitrina (5 каналов, официальные 1080p): пробуем параллельно,
    # чтобы медленные/нестабильные прокси не растягивали запуск.
    mv_candidates = list(dict.fromkeys(working_mv + working_rt))
    if mv_candidates:
        mv_deadline = min(t0 + 720, time.time() + 180)
        with ThreadPoolExecutor(max_workers=len(MV_BY_TVG)) as ex:
            futs = {
                ex.submit(resolve_via_proxies, mv_candidates, "mv", key, mv_deadline): (tvg_id, key)
                for tvg_id, key in MV_BY_TVG.items()
            }
            for fut in as_completed(futs):
                tvg_id, key = futs[fut]
                try:
                    u = fut.result()
                except Exception:
                    u = None
                if u:
                    resolved[tvg_id] = u
                    print(f"  resolved {tvg_id} via proxy (mediavitrina)", flush=True)
                else:
                    print(f"  mediavitrina {tvg_id}: не удалось обновить токен", flush=True)
    else:
        print("  mediavitrina: рабочих прокси не найдено, пробуем напрямую при сборке", flush=True)
    # ОТР (webcaster, токен ~12 ч)
    if working_rt:
        deadline = min(t0 + 780, time.time() + 120)
        u = resolve_via_proxies(working_rt, "otr", "", deadline)
        if u:
            resolved["OTR.ru"] = u
            print("  resolved OTR.ru via proxy", flush=True)
        else:
            print("  OTR.ru: прокси не сработали, попробуем напрямую при сборке", flush=True)
    build_playlist.PROXY = None
    msgs = build_playlist.build(resolved=resolved)
    print("\n".join(msgs))
    print(f"resolved via proxies: {len(resolved)}/13, total {time.time()-t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
