# -*- coding: utf-8 -*-
"""Полная пересборка personal.m3u и personal_no_tokens.m3u.

Запуск вручную:   python build_playlist.py
В GitHub Actions: ci_update.py (каждые 6 часов, ПК не нужен).

Что обновляется:
  - токены Rutube: ТНТ, Пятница!, ТВ-3, Суббота!, ТНТ4, Че!, Ю (долгоживущие, до ~2036);
  - токены mediavitrina (~5–7 дней): Пятый, СТС, РЕН ТВ, Домашний, Карусель (1080p);
  - ссылка ОТР (webcaster, токен ~12 ч);
  - статические ссылки проверяются на доступность (при сбое остаётся прежняя ссылка).
В GitHub Actions токены mediavitrina, Rutube и ОТР обновляются через RU-прокси.
Готовые файлы копируются в O:\\ (если диск есть).
"""
import datetime
import gzip
import html as _html
import json
import os
import re
import ssl
import sys
import threading
import urllib.error
import urllib.parse as _up
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
M3U = os.path.join(HERE, "personal.m3u")
NO_TOKENS = os.path.join(HERE, "personal_no_tokens.m3u")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# Если задан (например, из ci_update.py для GitHub Actions) — запросы к ОТР
# идут через этот HTTP-прокси: "ip:port".
PROXY = None

# EPG (XMLTV): общий гид iptvx.one (редирект на doas.top/epg_lite.xml.gz).
# tvg-id в плейлисте соответствуют ID каналов в этом EPG.
EPG_URL = "https://doas.top/epg_lite.xml.gz"
EPG_IDS = {
    "ChannelOne.ru": "pervy",
    "Russia1.ru": "rossia1",
    "MatchTV.ru": "match-tv",
    "NTV.ru": "ntv",
    "Channel5.ru": "5kanal-ru",
    "TVCentr.ru": "tvcentr",
    "RussiaK.ru": "kultura",
    "STS.ru": "sts",
    "RENTV.ru": "rentv",
    "OTR.ru": "otr",
    "TNT.ru": "tnt",
    "Domashniy.ru": "domashny",
    "Russia24.ru": "rossia-24",
    "Friday.ru": "piatnica",
    "TV3.ru": "tv3-ru",
    "Carousel.ru": "karusel",
    "Zvezda.ru": "zvezda",
    "Che.ru": "che",
    "U.ru": "yu",
    "2x2.ru": "2na2",
    "Subbota.ru": "super",
    "Solnce.ru": "solnce",
    "Mir.ru": "mir",
    "TNT4.ru": "tnt4",
}

RT = {
    "TNT.ru": "546602986e6a424d74d594876ddb3f04",
    "friday": "9f87a9a0cecbe773be6fddcbd93585ac",
    "tv3": "7bf12d9c050f9a7ef3728db5730432ae",
    "subbota": "310744c10a5809da38aa445c952976da",
    "TNT4.ru": "c801a7087e29a097192d74c270fbc6c1",
    "Che.ru": "5bbff90167d1b1d88fda92376ec7a651",
    "u": "5c9327074e25ca86f3111d4085cbbb65",
}

# Официальные потоки mediavitrina (1080p). Токен живёт ~5–7 дней,
# поэтому ссылку нужно периодически переполучать через API.
# key: (a, b, application_id)
MV = {
    "5tv": ("tv5", "5tv", "5tv_web"),
    "STS.ru": ("ctc", "ctc", "ctcmedia_web"),
    "RENTV.ru": ("nmg", "rentv", "rentv_web"),
    "dom": ("dom", "domashniy", "dom_web"),
    "Carousel.ru": ("karusel", "karusel", "ao___karusel____web"),
    "Che.ru": ("che", "che", "che_web"),
}

# egress_version_id общий для всех каналов mediavitrina и периодически меняется
# (при устаревшем значении API отвечает HTTP 409). Значение обновляется
# автоматически из player.html, а константа ниже — запасной вариант.
MV_EGRESS = "19102139"
MV_PLAYER_URL = ("https://player.mediavitrina.ru/karusel/karusel/"
                 "ao___karusel____web/67ad9799d21cf/player.html")
_MV_EGRESS_LOCK = threading.Lock()

# Запасные ссылки для токен-каналов: если обновить ссылку не удалось и в
# прежнем плейлисте канала нет, канал всё равно остаётся в списке (24 канала).
FALLBACK = {
    "Channel5.ru": "https://edge05p.mediavitrina.ru/hls-livef7/5tv/index.m3u8?token=v2.fjP68Y9emRbzd4jjza1RxSSPgVH7CcGoURmYwCm_53U.5EnGiphVSWBTdYJPqrCuogUMkikLwp6i9eIM8P59g2Q.1799176892.c0bcf9e83f2131936e3ff00d1fca2cc0",
    "STS.ru": "https://edge08d.mediavitrina.ru/hls-livef5/ctc/index.m3u8?token=v2.zoJko__DMGPAdTvSDRS3LiCRpcWJQj0ICip1kq8ama4.dNXyfcdTE9iE95sKsLO_O6UkEGDTMRxSWGjG5Rv17iY.1799176893.08fae2104920eff3ada3961523cfbf10",
    "RENTV.ru": "https://edge03p.mediavitrina.ru/hls-livef5/ren-tv/index.m3u8?token=v2.V1Ok0RaQ-cwsNJNucK1o4C9BUhLzYdn9CbqjbjUKaTA.CdBjevPPsBlIbfWnbPgyuMfMSM1WwfuiTy-ogBKVhYU.1799176893.d71d7904844055ea0a66f88b91efc35d",
    "OTR.ru": "https://bl.webcaster.pro/media/start/free_b21cbfeec1a09d5cc81f1d784c3cf5f4/5_2972636396/c871be5ae4090653226dbb2b2df499ba/1798615294.m3u8?sr=65&seek=1798568400&",
    "TNT.ru": "https://bl.rutube.ru/livestream/546602986e6a424d74d594876ddb3f04/index.m3u8?s=SH7U6Jm6Hhc9WZRfsm3bwQ&e=2098572094&scheme=https",
    "Domashniy.ru": "https://edge06d.mediavitrina.ru/hls-livef5/ctc-dom/index.m3u8?token=v2.OTUrb1Q8zEj72VCfiIQM_fM3gKE8z1_Rl2h-epN-qU4.aiSbRGtcUQGlurrI7hA11l7ADzL25iq1Cw4a0XQiVPw.1799176895.01b62daed0ad84521140d66862c3f174",
    "Friday.ru": "https://bl.rutube.ru/livestream/9f87a9a0cecbe773be6fddcbd93585ac/index.m3u8?s=7bNXCTWu8opTrLKJteEaTg&e=2098572095&scheme=https",
    "TV3.ru": "https://bl.rutube.ru/livestream/7bf12d9c050f9a7ef3728db5730432ae/index.m3u8?s=UHAbz8hUYtyt9Cv7zAs25w&e=2098572096&scheme=https",
    "Carousel.ru": "https://edge04p.mediavitrina.ru/hls-livef8/karuselhd/index.m3u8?token=v2.7ia-o9z1BfFSySIl7u8BS3lFkz2rQcnyg5js_SKu4Y0.vdJKFA1_hMwtXBUg6YSq8gwAhKMA6iqelEAaAen9a7Y.1799176896.565827f015fa6c7a6d538c6054dd02b3",
    "Che.ru": "https://bl.rutube.ru/livestream/5bbff90167d1b1d88fda92376ec7a651/index.m3u8?s=tJrqPVtchFd9AD_jmANRHA&e=2098572096&scheme=https",
    "U.ru": "https://bl.rutube.ru/livestream/5c9327074e25ca86f3111d4085cbbb65/index.m3u8?s=X9K0y8ZXR2BCkS6zCBt01Q&e=2098572097&scheme=https",
    "Subbota.ru": "https://bl.rutube.ru/livestream/310744c10a5809da38aa445c952976da/index.m3u8?s=4VF6Ha-UG76DbaOAZlQ7jQ&e=2098572097&scheme=https",
    "TNT4.ru": "https://bl.rutube.ru/livestream/c801a7087e29a097192d74c270fbc6c1/index.m3u8?s=e4X9Hjw_tnY8GAHjyOoQ_g&e=2098572097&scheme=https",
}

# (tvg-id, display name, logo, source, quality, note)
# source: ("static", url) | ("rt", key) | ("mv", key) | ("otr", "")
CHANNELS = [
 ("ChannelOne.ru", "Первый канал HD", "https://i.imgur.com/1IqCGe9.png", ("static", "https://edge02.1internet.tv/dash-live2/streams/1tv-dvr/1tvdash.mpd"), "1280x720 (DASH)", "Официальный поток 1tv.ru"),
 ("Russia1.ru", "Россия 1 HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/6/64/Russia-1.svg/960px-Russia-1.svg.png", ("static", "https://live-gtrk.smotrim.ru/vgtrk/0/russia1-hd/index.m3u8"), "1920x1080", "Официальный «Смотрим» (VGTRK), МСК"),
 ("MatchTV.ru", "МАТЧ! HD", "https://raw.githubusercontent.com/nikolosokin-collab/iptv-m3u/main/logos/match.png", ("static", "https://bl.video.matchtv.ru/media/playlist/free_d46d0cf1712c0542ec7fd4f0808f600a_hd/17_89756005/1080/e6bef86de8a133cd7b27deb040758a00/4796141934.m3u8"), "1280x720", "Официальный бесплатный поток matchtv.ru, МСК"),
 ("NTV.ru", "НТВ HD", "https://i.imgur.com/DtQX5P2.png", ("static", "https://cdn.ntv.ru/ntv0/playlist.m3u8"), "1920x1080", "Официальный CDN НТВ, ntv0 = +0 МСК"),
 ("Channel5.ru", "Пятый канал HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/c/c0/5-tv_logo_%282023%29.svg/960px-5-tv_logo_%282023%29.svg.png", ("mv", "5tv"), "1920x1080", "Официальный поток mediavitrina (5tv.ru); токен ~5–7 дней, обновляется в GitHub Actions через RU-прокси"),
 ("TVCentr.ru", "ТВ Центр HD", "https://i.imgur.com/ZP0D6Rd.png", ("static", "https://fs.uplink.kz/tvc/mono.m3u8?token=onlinetv"), "1920x1080", "Статический поток (uplink.kz), 1080p"),
 ("RussiaK.ru", "Культура HD", "https://i.imgur.com/S12gaLc.png", ("static", "https://live.smotrim.ru/vgtrk/0/kultura-hd/index.m3u8"), "до 1920x1080", "Официальный «Смотрим» (VGTRK), МСК"),
 ("STS.ru", "СТС HD", "https://i.imgur.com/y9bpqUD.png", ("mv", "sts"), "1920x1080", "Официальный поток mediavitrina (ctc.ru); токен ~5–7 дней, обновляется в GitHub Actions через RU-прокси"),
 ("RENTV.ru", "РЕН ТВ HD", "https://i.imgur.com/18TAzYV.png", ("mv", "rentv"), "1920x1080", "Официальный поток mediavitrina (ren.tv); токен ~5–7 дней, обновляется в GitHub Actions через RU-прокси"),
 ("OTR.ru", "ОТР HD", "https://i.imgur.com/QyZvT3e.png", ("otr", ""), "1280x720", "Официальный поток otr-online.ru/online (webcaster), МСК; ссылка с токеном ~12 ч, обновляется автоматически"),
 ("TNT.ru", "ТНТ HD", "https://i.imgur.com/1WqIPOB.png", ("rt", "tnt"), "1920x1080", "Официальный поток Rutube (прямой эфир ТНТ), МСК"),
 ("Domashniy.ru", "Домашний HD", "https://i.imgur.com/e8wlMIt.png", ("mv", "dom"), "1920x1080", "Официальный поток mediavitrina (domashniy.ru); токен ~5–7 дней, обновляется в GitHub Actions через RU-прокси"),
 ("Russia24.ru", "Россия 24 HD", "https://i.imgur.com/tpqsFzm.png", ("static", "https://live.smotrim.ru/vgtrk/0/russia24-hd/index.m3u8"), "1920x1080", "Официальный «Смотрим» (VGTRK), МСК"),
 ("Friday.ru", "Пятница! HD", "https://i.imgur.com/UfmlXxe.png", ("rt", "friday"), "1920x1080", "Официальный поток Rutube (прямой эфир Пятницы), МСК"),
 ("TV3.ru", "ТВ-3 HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/9/9e/%D0%A2V3_logo_2023.svg/500px-%D0%A2V3_logo_2023.svg.png", ("rt", "tv3"), "1920x1080", "Официальный поток Rutube (прямой эфир ТВ-3), МСК"),
 ("Carousel.ru", "Карусель HD", "https://i.imgur.com/4wmnx1W.png", ("mv", "karusel"), "1920x1080", "Официальный поток mediavitrina (karusel-tv.ru); токен ~5–7 дней, обновляется в GitHub Actions через RU-прокси"),
 ("Zvezda.ru", "Звезда HD", "https://i.imgur.com/4PAcpfM.png", ("static", "https://tvchannelstream1.tvzvezda.ru/cdn/tvzvezda/playlist.m3u8"), "1920x1080", "Официальный поток телеканала «Звезда»"),
 ("Che.ru", "Че (576p)", "https://i.imgur.com/ZOcDGpB.png", ("rt", "che"), "1024x576", "Официальный поток Rutube (прямой эфир Че), МСК"),
 ("U.ru", "Ю HD", "https://raw.githubusercontent.com/nikolosokin-collab/iptv-m3u/main/logos/yu.png", ("rt", "u"), "1280x720", "Официальный поток Rutube (прямой эфир Ю), МСК"),
 ("2x2.ru", "2x2 HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/6/6c/2x2_TV_Logo.svg/1920px-2x2_TV_Logo.svg.png", ("static", "http://185.23.80.23:8080/2x2/index.m3u8"), "1920x1080", "IPTV-поток 1080p"),
 ("Subbota.ru", "Суббота! HD", "https://i.imgur.com/nsk8PpB.png", ("rt", "subbota"), "1920x1080", "Официальный поток Rutube (прямой эфир Субботы!), МСК"),
 ("Solnce.ru", "Солнце (576p)", "https://i.imgur.com/HCefxaK.png", ("static", "https://tv.mediacdn.ru/live/solntse/playlist_3000k.m3u8"), "1024x576", "CDN mediacdn (Газпром-Медиа)"),
 ("Mir.ru", "МИР HD", "https://i.imgur.com/L2slsbG.png", ("static", "https://hls-mirtv.cdnvideo.ru/mirtv-parampublish/mirtv_2500/playlist.m3u8"), "1920x1080", "Официальный CDN «Мир» (mirtv_2500 = +0 МСК)"),
 ("TNT4.ru", "ТНТ4 HD", "https://i.imgur.com/gBokU5i.png", ("rt", "tnt4"), "1920x1080", "Официальный поток Rutube (прямой эфир ТНТ4), МСК"),
]


def fetch(url, headers=None, timeout=20, limit=400000, proxy=None):
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    if proxy:
        ph = "http://" + proxy
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": ph, "https": ph}))
        cm = opener.open(req, timeout=timeout)
    else:
        cm = urllib.request.urlopen(req, timeout=timeout, context=CTX)
    with cm as r:
        raw = r.read(limit)
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return raw


def rt_url(key, proxy=None):
    px = PROXY if proxy is None else proxy
    vid = RT[key]
    js = fetch(f"https://rutube.ru/api/play/options/{vid}/?format=json", {"Referer": "https://rutube.ru/"}, timeout=(12 if px else 20), proxy=px).decode("utf-8", "replace")
    js = js.replace("\\u0026", "&").replace("\\/", "/")
    urls = sorted(set(re.findall(r'https?://[^"\\]+?\.m3u8[^"\\]*', js)))
    if not urls:
        raise RuntimeError("нет m3u8 в ответе Rutube")
    return urls[0]


def _mv_egress_from_text(text):
    m = re.search(r'egress_version_id=(\d+)', text)
    return m.group(1) if m else None


def _discover_mv_egress(proxy=None):
    """Ищет актуальный egress_version_id в плеере mediavitrina."""
    px = PROXY if proxy is None else proxy
    tmo = 12 if px else 20
    ref = {"Referer": "https://www.karusel-tv.ru/"}
    player_urls = [MV_PLAYER_URL]
    errors = []
    for use_px in ([px, None] if px else [None]):
        # 1) известная страница плеера
        for u in list(player_urls):
            try:
                t = fetch(u, ref, timeout=tmo, proxy=use_px).decode("utf-8", "replace")
                ver = _mv_egress_from_text(t)
                if ver:
                    return ver
                errors.append(f"{u}: egress_version_id не найден")
            except Exception as e:
                errors.append(f"{u}: {e}")
        # 2) страница Карусели -> livetv2.min.js -> актуальный player.html
        try:
            home = fetch("https://www.karusel-tv.ru/", timeout=tmo, proxy=use_px).decode("utf-8", "replace")
            m = re.search(r'(["\'])([^"\']*livetv2\.min\.js[^"\']*)\1', home)
            if m:
                js_url = _up.urljoin("https://www.karusel-tv.ru/", _html.unescape(m.group(2)))
                js = fetch(js_url, {"Referer": "https://www.karusel-tv.ru/"}, timeout=tmo, proxy=use_px).decode("utf-8", "replace")
                pm = re.search(r'https://player\.mediavitrina\.ru/[^"\'\s<>]+/player\.html', js)
                if pm and pm.group(0) not in player_urls:
                    player_urls.append(pm.group(0))
                    t = fetch(pm.group(0), ref, timeout=tmo, proxy=use_px).decode("utf-8", "replace")
                    ver = _mv_egress_from_text(t)
                    if ver:
                        return ver
            errors.append("не найден актуальный player.html на karusel-tv.ru")
        except Exception as e:
            errors.append(f"karusel-tv.ru: {e}")
    raise RuntimeError("не удалось определить egress_version_id mediavitrina: " + "; ".join(errors[-3:]))


def refresh_mv_egress(proxy=None, stale=None):
    """Обновляет глобальный MV_EGRESS (потокобезопасно)."""
    global MV_EGRESS
    with _MV_EGRESS_LOCK:
        if stale is not None and MV_EGRESS != stale:
            return MV_EGRESS
        ver = _discover_mv_egress(proxy=proxy)
        if ver:
            MV_EGRESS = ver
        return MV_EGRESS


def mv_url(key, proxy=None):
    """Свежая HLS-ссылка официального потока mediavitrina (1080p).
    Токен в ссылке живёт ~5–7 дней, поэтому переполучается при каждой сборке.
    Через российский прокси (proxy) API отдаёт рабочий поток; при запросе
    с зарубежного IP может вернуть geo-заглушку — её отбраковываем.
    При HTTP 409 (устарел egress_version_id) версия обновляется и запрос повторяется."""
    px = PROXY if proxy is None else proxy
    a, b, slug = MV[key]
    headers = {"Referer": "https://player.mediavitrina.ru/",
               "Origin": "https://player.mediavitrina.ru"}
    for attempt in range(2):
        ver = MV_EGRESS
        api = (f"https://media.mediavitrina.ru/balancer/v3/{a}/{b}/streams.json"
               f"?application_id={slug}&player_referer_hostname=player.mediavitrina.ru"
               f"&egress_version_id={ver}")
        try:
            js = json.loads(fetch(api, headers, timeout=(12 if px else 20), proxy=px).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 409 and attempt == 0:
                refresh_mv_egress(proxy=px, stale=ver)
                continue
            raise
        hls = js.get("hls") or []
        if not hls:
            raise RuntimeError("нет hls в ответе mediavitrina")
        if str(js.get("country", "")).upper() != "RU":
            raise RuntimeError("mediavitrina выдала поток для не-РФ IP (прокси не в РФ?)")
        url = hls[0]
        if "georestrictions" in url:
            raise RuntimeError("mediavitrina вернула geo-заглушку (прокси не в РФ?)")
        return url
    raise RuntimeError("mediavitrina: не удалось подобрать egress_version_id")


def otr_url(proxy=None):
    """Официальный поток ОТР с otr-online.ru/online (плеер webcaster).
    Ссылка на m3u8 содержит одноразовый токен, живущий ~12 часов, поэтому
    берётся заново при каждой пересборке: страница online -> iframe webcaster ->
    feed/start -> media/start -> m3u8 (до 1280x720, без geo-заглушек)."""
    px = PROXY if proxy is None else proxy
    t = (15 if px else 20)
    page = fetch("https://otr-online.ru/online/", timeout=t, proxy=px).decode("utf-8", "replace")
    m = re.search(r'https://otr\.webcaster\.pro/schedule\?[^"\'\s<>]+', page)
    if not m:
        raise RuntimeError("не найден iframe webcaster на otr-online.ru/online")
    sched_url = _html.unescape(m.group(0))
    sched = fetch(sched_url, {"Referer": "https://otr-online.ru/"}, timeout=t, proxy=px).decode("utf-8", "replace")
    m = re.search(r'https://bl\.webcaster\.pro/feed/start/[^"\'\s<>]+', sched)
    if not m:
        raise RuntimeError("не найден feed/start в webcaster")
    feed_url = _up.unquote(_html.unescape(m.group(0)))
    feed = fetch(feed_url, {"Referer": "https://otr.webcaster.pro/"}, timeout=t, proxy=px).decode("utf-8", "replace")
    m = re.search(r'https://bl\.webcaster\.pro/media/start/[^\]<\s"\']+', feed)
    if not m:
        raise RuntimeError("не найден media/start в feed webcaster")
    media_url = _up.unquote(m.group(0))
    media = fetch(media_url, {"Referer": "https://otr.webcaster.pro/"}, timeout=t, proxy=px).decode("utf-8", "replace")
    m = re.search(r'https://bl\.webcaster\.pro/media/[^\]<\s"\']+\.m3u8[^\]<\s"\']*', media)
    if not m:
        raise RuntimeError("не найден m3u8 в ответе webcaster")
    url = _html.unescape(_up.unquote(m.group(0)))
    master = fetch(url, {"Referer": "https://otr.webcaster.pro/"}, timeout=t, proxy=px).decode("utf-8", "replace")
    if "#EXTM3U" not in master:
        raise RuntimeError("webcaster вернул не m3u8")
    return url


def read_existing(path):
    """tvg-id -> url из текущего плейлиста (как запасной вариант при сбое)."""
    res = {}
    if not os.path.exists(path):
        return res
    lines = open(path, encoding="utf-8").read().splitlines()
    for i, line in enumerate(lines):
        if line.startswith("#EXTINF") and i + 1 < len(lines):
            m = re.search(r'tvg-id="([^"]+)"', line)
            if m:
                res[m.group(1)] = lines[i + 1].strip()
    return res


def build(verbose=False, resolved=None):
    """Пересобирает personal.m3u и personal_no_tokens.m3u. Возвращает список сообщений.
    resolved: необязательный словарь {tvg-id: url} — уже полученные токен-ссылки
    (например, добытые ci_update.py через разные российские прокси)."""
    resolved = resolved or {}
    msgs = []
    old = read_existing(M3U)
    header = f'#EXTM3U x-tvg-url="{EPG_URL}" url-tvg="{EPG_URL}"'
    m3u = [header]
    nt = [header]
    for tvg_id, name, logo, src, quality, note in CHANNELS:
        kind, val = src
        url = None
        if kind == "static":
            # проверяем доступность; если сервер молчит — пробуем прежнюю ссылку
            try:
                fetch(val, limit=2048, timeout=10)
                url = val
            except Exception as e:
                if old.get(tvg_id):
                    url = old[tvg_id]
                    msgs.append(f"{name}: источник недоступен ({e}), оставлена прежняя ссылка")
                else:
                    url = val
                    msgs.append(f"{name}: источник недоступен ({e})")
        else:
            try:
                if kind == "rt":
                    url = resolved.get(tvg_id) or rt_url(val)
                elif kind == "mv":
                    url = resolved.get(tvg_id) or mv_url(val)
                elif kind == "otr":
                    url = resolved.get(tvg_id) or otr_url()
            except Exception as e:
                url = old.get(tvg_id) or FALLBACK.get(tvg_id)
                msgs.append(f"{name}: ошибка обновления ({e})" +
                            (", оставлена прежняя ссылка" if old.get(tvg_id) and url == old.get(tvg_id)
                             else (", взята запасная ссылка" if url else "")))
        if not url:
            url = FALLBACK.get(tvg_id)
        if not url:
            msgs.append(f"{name}: НЕТ ссылки — канал пропущен")
            continue
        eid = EPG_IDS.get(tvg_id, tvg_id)
        m3u.append(f'#EXTINF:-1 tvg-id="{eid}" tvg-name="{name}" tvg-logo="{logo}" group-title="Центральные",{name}')
        m3u.append(url)
        nt.append(m3u[-2]); nt.append(url)
        if verbose:
            print("ok", name, flush=True)

    got = (len(m3u) - 1) // 2
    if got != len(CHANNELS):
        raise RuntimeError(f"Собрано {got} из {len(CHANNELS)} каналов — плейлист не записан")
    with open(M3U, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(m3u) + "\n")
    with open(NO_TOKENS, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(nt) + "\n")

    # копия на диск O:\ (если есть)
    drive = "O:\\"
    if os.path.isdir(drive):
        try:
            import shutil
            shutil.copyfile(M3U, os.path.join(drive, "personal.m3u"))
            shutil.copyfile(NO_TOKENS, os.path.join(drive, "personal_no_tokens.m3u"))
            msgs.append("Файлы скопированы в O:\\")
        except Exception as e:
            msgs.append(f"Не удалось скопировать в O:\\: {e}")
    msgs.append(f"Готово: {len(m3u)//2} каналов, {datetime.datetime.now():%d.%m.%Y %H:%M}")
    return msgs


if __name__ == "__main__":
    res = build(verbose=True)
    print("\n".join(res))
