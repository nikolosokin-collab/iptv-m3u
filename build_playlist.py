# -*- coding: utf-8 -*-
"""Полная пересборка personal.m3u и personal_no_tokens.m3u со свежими токенами.

Запуск вручную:   python build_playlist.py
Автообновление:   задача Планировщика (см. autostart_install.bat) запускает этот
                  скрипт каждые 6 часов; tv_server.py вызывает его при запросе
                  плейлиста, если прошло больше 6 часов.

Что обновляется:
  - токены mediavitrina: Пятый, СТС, РЕН ТВ, Домашний, Карусель, Че (~7 дней);
  - токены Rutube: ТНТ, Пятница!, ТВ-3, Суббота!, ТНТ4 (долгоживущие, до ~2036);
  - остальные ссылки проверяются на доступность (при сбое остаётся прежняя ссылка).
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

# Если задан (например, из ci_update.py для GitHub Actions) — запросы к API
# mediavitrina/Rutube идут через этот HTTP-прокси: "ip:port".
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

MV = {
    "5tv": ("tv5", "5tv", "5tv_web", "18724871"),
    "sts": ("ctc", "ctc", "ctcmedia_web", "18785895"),
    "rentv": ("nmg", "rentv", "rentv_web", "18797531"),
    "dom": ("dom", "domashniy", "dom_web", "18724869"),
    "karusel": ("karusel", "karusel", "ao___karusel____web", "18727003"),
    "che": ("che", "che", "che_web", "18724867"),
    "tvc": ("default_2026", "tvc", "tvc_web", "18837117"),
}
RT = {
    "tnt": "546602986e6a424d74d594876ddb3f04",
    "friday": "9f87a9a0cecbe773be6fddcbd93585ac",
    "tv3": "7bf12d9c050f9a7ef3728db5730432ae",
    "subbota": "310744c10a5809da38aa445c952976da",
    "tnt4": "c801a7087e29a097192d74c270fbc6c1",
}

# (tvg-id, display name, logo, source, quality, note)
# source: ("static", url) | ("mv", key) | ("rt", key)
CHANNELS = [
 ("ChannelOne.ru", "Первый канал HD", "https://i.imgur.com/1IqCGe9.png", ("static", "https://edge02.1internet.tv/dash-live2/streams/1tv-dvr/1tvdash.mpd"), "1280x720 (DASH)", "Официальный поток 1tv.ru"),
 ("Russia1.ru", "Россия 1 HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/6/64/Russia-1.svg/960px-Russia-1.svg.png", ("static", "https://live-gtrk.smotrim.ru/vgtrk/0/russia1-hd/index.m3u8"), "1920x1080", "Официальный «Смотрим» (VGTRK), МСК"),
 ("MatchTV.ru", "МАТЧ! HD", "https://iptvx.one/picons/match-tv.png", ("static", "https://bl.video.matchtv.ru/media/playlist/free_d46d0cf1712c0542ec7fd4f0808f600a_hd/17_89756005/1080/e6bef86de8a133cd7b27deb040758a00/4796141934.m3u8"), "1280x720", "Официальный бесплатный поток matchtv.ru, МСК"),
 ("NTV.ru", "НТВ HD", "https://i.imgur.com/DtQX5P2.png", ("static", "https://cdn.ntv.ru/ntv0/playlist.m3u8"), "1920x1080", "Официальный CDN НТВ, ntv0 = +0 МСК"),
 ("Channel5.ru", "Пятый канал HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/c/c0/5-tv_logo_%282023%29.svg/960px-5-tv_logo_%282023%29.svg.png", ("mv", "5tv"), "1920x1080", "Официальный поток mediavitrina (5tv.ru); токен ~7 дней"),
 ("TVCentr.ru", "ТВ Центр HD", "https://i.imgur.com/ZP0D6Rd.png", ("mv", "tvc"), "1920x1080", "Официальный поток mediavitrina (tvc.ru/Live); токен ~7 дней"),
 ("RussiaK.ru", "Культура HD", "https://i.imgur.com/S12gaLc.png", ("static", "https://live.smotrim.ru/vgtrk/0/kultura-hd/index.m3u8"), "до 1920x1080", "Официальный «Смотрим» (VGTRK), МСК"),
 ("STS.ru", "СТС HD", "https://i.imgur.com/y9bpqUD.png", ("mv", "sts"), "1920x1080", "Официальный поток mediavitrina (ctc.ru); токен ~7 дней"),
 ("RENTV.ru", "РЕН ТВ HD", "https://i.imgur.com/18TAzYV.png", ("mv", "rentv"), "1920x1080", "Официальный поток mediavitrina (ren.tv); токен ~7 дней"),
 ("OTR.ru", "ОТР HD", "https://i.imgur.com/QyZvT3e.png", ("otr", ""), "1280x720", "Официальный поток otr-online.ru/online (webcaster), МСК; ссылка с токеном ~12 ч, обновляется автоматически"),
 ("TNT.ru", "ТНТ HD", "https://i.imgur.com/1WqIPOB.png", ("rt", "tnt"), "1920x1080", "Официальный поток Rutube (прямой эфир ТНТ), МСК"),
 ("Domashniy.ru", "Домашний HD", "https://i.imgur.com/e8wlMIt.png", ("mv", "dom"), "1920x1080", "Официальный поток mediavitrina (domashniy.ru); токен ~7 дней"),
 ("Russia24.ru", "Россия 24 HD", "https://i.imgur.com/tpqsFzm.png", ("static", "https://live.smotrim.ru/vgtrk/0/russia24-hd/index.m3u8"), "1920x1080", "Официальный «Смотрим» (VGTRK), МСК"),
 ("Friday.ru", "Пятница! HD", "https://i.imgur.com/UfmlXxe.png", ("rt", "friday"), "1920x1080", "Официальный поток Rutube (прямой эфир Пятницы), МСК"),
 ("TV3.ru", "ТВ-3 HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/9/9e/%D0%A2V3_logo_2023.svg/500px-%D0%A2V3_logo_2023.svg.png", ("rt", "tv3"), "1920x1080", "Официальный поток Rutube (прямой эфир ТВ-3), МСК"),
 ("Carousel.ru", "Карусель HD", "https://i.imgur.com/4wmnx1W.png", ("mv", "karusel"), "1920x1080", "Официальный поток mediavitrina (karusel-tv.ru); токен ~7 дней"),
 ("Zvezda.ru", "Звезда HD", "https://i.imgur.com/4PAcpfM.png", ("static", "https://tvchannelstream1.tvzvezda.ru/cdn/tvzvezda/playlist.m3u8"), "1920x1080", "Официальный поток телеканала «Звезда»"),
 ("Che.ru", "Че (480p)", "https://i.imgur.com/ZOcDGpB.png", ("mv", "che"), "854x480", "Официальный поток mediavitrina (chetv.ru); токен ~7 дней; максимум 480p"),
 ("U.ru", "Ю HD", "https://upload.wikimedia.org/wikipedia/ru/a/ac/%D0%9B%D0%BE%D0%B3%D0%BE%D1%82%D0%B8%D0%BF_%D1%82%D0%B5%D0%BB%D0%B5%D0%BA%D0%B0%D0%BD%D0%B0%D0%BB%D0%B0_%C2%AB%D0%AE%C2%BB_%28%D1%81_3_%D1%81%D0%B5%D0%BD%D1%82%D1%8F%D0%B1%D1%80%D1%8F_2018_%D0%B3%D0%BE%D0%B4%D0%B0%29.png", ("static", "https://cdn-01.bonus-tv.ru/u/index.m3u8"), "1280x720", "Поток bonus-tv.ru"),
 ("2x2.ru", "2x2 HD", "https://upload.wikimedia.org/wikipedia/commons/thumb/6/6c/2x2_TV_Logo.svg/1920px-2x2_TV_Logo.svg.png", ("static", "http://185.23.80.23:8080/2x2/index.m3u8"), "1920x1080", "IPTV-поток 1080p"),
 ("Subbota.ru", "Суббота! HD", "https://i.imgur.com/nsk8PpB.png", ("rt", "subbota"), "1920x1080", "Официальный поток Rutube (прямой эфир Субботы!), МСК"),
 ("Solnce.ru", "Солнце (576p)", "https://i.imgur.com/HCefxaK.png", ("static", "https://tv.mediacdn.ru/live/solntse/playlist_3000k.m3u8"), "1024x576", "CDN mediacdn (Газпром-Медиа)"),
 ("Mir.ru", "МИР HD", "https://i.imgur.com/L2slsbG.png", ("static", "https://hls-mirtv.cdnvideo.ru/mirtv-parampublish/mirtv_2500/playlist.m3u8"), "1920x1080", "Официальный CDN «Мир» (mirtv_2500 = +0 МСК)"),
 ("TNT4.ru", "ТНТ4 HD", "https://i.imgur.com/gBokU5i.png", ("rt", "tnt4"), "1920x1080", "Официальный поток Rutube (прямой эфир ТНТ4), МСК"),
]

# Каналы с токенами mediavitrina: для версии без токенов заменяем на SD-версии
NO_TOKEN_REPLACE = {
    "Channel5.ru": ("Пятый канал (576p)", "https://flussonic.mkpnet.ru/tv-a5ff8c7a86c8b951/video.m3u8"),
    "STS.ru": ("СТС (576p)", "http://178.134.1.158:8081/CTC/index.m3u8"),
    "RENTV.ru": ("РЕН ТВ (576p)", "http://185.23.80.23:8080/REN/index.m3u8"),
    "Domashniy.ru": ("Домашний (576p)", "http://flussonic.mkpnet.ru/tv-b515ccce67923f8a/video.m3u8"),
    "Carousel.ru": ("Карусель (576p)", "https://stream.russian-tv.com/stream?channel=karusel"),
    "Che.ru": ("Че (450p)", "https://zabava-htlive.cdn.ngenix.net/hls/CH_PERETZ/variant.m3u8"),
    "TVCentr.ru": ("ТВ Центр (480p)", "https://tvc-hls.cdnvideo.ru/tvc-res/smil:vd9221.smil/playlist.m3u8"),
}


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


def mv_url(key):
    a, b, slug, ver = MV[key]
    api = (f"https://media.mediavitrina.ru/balancer/v3/{a}/{b}/streams.json"
           f"?application_id={slug}&player_referer_hostname=player.mediavitrina.ru&egress_version_id={ver}")
    js = json.loads(fetch(api, {"Referer": "https://player.mediavitrina.ru/", "Origin": "https://player.mediavitrina.ru"}, timeout=(12 if PROXY else 20), proxy=PROXY).decode("utf-8", "replace"))
    hls = js.get("hls") or []
    if not hls:
        raise RuntimeError("нет hls в ответе балансера")
    if "georestrictions" in hls[0]:
        # с зарубежного IP (например, GitHub Actions) mediavitrina отдаёт
        # заглушку georestrictions вместо рабочего потока
        raise RuntimeError("mediavitrina вернула geo-заглушку (нужен российский IP)")
    return hls[0]


def rt_url(key):
    vid = RT[key]
    js = fetch(f"https://rutube.ru/api/play/options/{vid}/?format=json", {"Referer": "https://rutube.ru/"}, timeout=(12 if PROXY else 20), proxy=PROXY).decode("utf-8", "replace")
    js = js.replace("\\u0026", "&").replace("\\/", "/")
    urls = sorted(set(re.findall(r'https?://[^"\\]+?\.m3u8[^"\\]*', js)))
    if not urls:
        raise RuntimeError("нет m3u8 в ответе Rutube")
    return urls[0]


def otr_url():
    """Официальный поток ОТР с otr-online.ru/online (плеер webcaster).
    Ссылка на m3u8 содержит одноразовый токен, живущий ~12 часов, поэтому
    берётся заново при каждой пересборке: страница online -> iframe webcaster ->
    feed/start -> media/start -> m3u8 (до 1280x720, без geo-заглушек)."""
    t = (15 if PROXY else 20)
    page = fetch("https://otr-online.ru/online/", timeout=t, proxy=PROXY).decode("utf-8", "replace")
    m = re.search(r'https://otr\.webcaster\.pro/schedule\?[^"\'\s<>]+', page)
    if not m:
        raise RuntimeError("не найден iframe webcaster на otr-online.ru/online")
    sched_url = _html.unescape(m.group(0))
    sched = fetch(sched_url, {"Referer": "https://otr-online.ru/"}, timeout=t, proxy=PROXY).decode("utf-8", "replace")
    m = re.search(r'https://bl\.webcaster\.pro/feed/start/[^"\'\s<>]+', sched)
    if not m:
        raise RuntimeError("не найден feed/start в webcaster")
    feed_url = _up.unquote(_html.unescape(m.group(0)))
    feed = fetch(feed_url, {"Referer": "https://otr.webcaster.pro/"}, timeout=t, proxy=PROXY).decode("utf-8", "replace")
    m = re.search(r'https://bl\.webcaster\.pro/media/start/[^\]<\s"\']+', feed)
    if not m:
        raise RuntimeError("не найден media/start в feed webcaster")
    media_url = _up.unquote(m.group(0))
    media = fetch(media_url, {"Referer": "https://otr.webcaster.pro/"}, timeout=t, proxy=PROXY).decode("utf-8", "replace")
    m = re.search(r'https://bl\.webcaster\.pro/media/[^\]<\s"\']+\.m3u8[^\]<\s"\']*', media)
    if not m:
        raise RuntimeError("не найден m3u8 в ответе webcaster")
    url = _html.unescape(_up.unquote(m.group(0)))
    master = fetch(url, {"Referer": "https://otr.webcaster.pro/"}, timeout=t, proxy=PROXY).decode("utf-8", "replace")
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
        try:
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
            elif kind == "mv":
                url = resolved.get(tvg_id) or mv_url(val)
            elif kind == "rt":
                url = resolved.get(tvg_id) or rt_url(val)
            elif kind == "otr":
                url = resolved.get(tvg_id) or otr_url()
        except Exception as e:
            url = old.get(tvg_id)
            msgs.append(f"{name}: ошибка обновления ({e})" + (", оставлена прежняя ссылка" if url else ""))
        if not url:
            msgs.append(f"{name}: НЕТ ссылки — канал пропущен")
            continue
        eid = EPG_IDS.get(tvg_id, tvg_id)
        m3u.append(f'#EXTINF:-1 tvg-id="{eid}" tvg-name="{name}" tvg-logo="{logo}" group-title="Центральные",{name}')
        m3u.append(url)
        if tvg_id in NO_TOKEN_REPLACE:
            nname, nurl = NO_TOKEN_REPLACE[tvg_id]
            nt.append(f'#EXTINF:-1 tvg-id="{eid}" tvg-name="{nname}" tvg-logo="{logo}" group-title="Центральные",{nname}')
            nt.append(nurl)
        else:
            nt.append(m3u[-2]); nt.append(url)
        if verbose:
            print("ok", name, flush=True)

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
