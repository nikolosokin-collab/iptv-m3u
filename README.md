# Автообновляемый M3U-плейлист через GitHub Actions

## Что это

GitHub Actions каждые 6 часов запускает `build_playlist.py`:
- обновляет токены mediavitrina (Пятый, СТС, РЕН ТВ, Домашний, Карусель, Че, ТВ Центр);
- обновляет токены Rutube (ТНТ, Пятница!, ТВ-3, Суббота!, ТНТ4);
- проверяет остальные потоки и при сбое оставляет прежнюю ссылку;
- коммитит свежие `personal.m3u` и `personal_no_tokens.m3u` обратно в репозиторий;
- в шапке плейлиста прописан EPG `x-tvg-url="https://doas.top/epg_lite.xml.gz"` (iptvx.one/EPG_LITE), а `tvg-id` каналов соответствуют ID этого гида (pervy, rossia1, match-tv, ntv, 5kanal-ru, tvcentr, kultura, sts, rentv, otr, tnt, domashny, rossia-24, piatnica, tv3-ru, karusel, zvezda, che, yu, 2na2, super, solnce, mir, tnt4).

В итоге у вас появляется **постоянная ссылка**, которую можно вставить в ТВ-плеер:

```
https://raw.githubusercontent.com/<ваш-логин>/<имя-репозитория>/main/personal.m3u
```

ПК при этом может быть выключен — всё делает GitHub.

## Пошаговая настройка (через сайт GitHub, 5–10 минут)

1. Зайдите на https://github.com (создайте аккаунт, если нет).
2. Нажмите **+ → New repository**.
   - Repository name: например `m3u`
   - Выберите **Public** (обязательно: raw-ссылка приватного репозитория не откроется без токена).
   - Нажмите **Create repository**.
3. На странице репозитория: **Add file → Upload files**.
   Перетащите из папки `D:\Project Open Code\Timecode\m3u\github_actions\` три файла:
   - `build_playlist.py`
   - `personal.m3u`
   - `personal_no_tokens.m3u`
   Нажмите **Commit changes**.
4. Добавьте workflow: **Add file → Create new file**.
   В поле имени файла введите (именно с точкой и слэшами):
   ```
   .github/workflows/update.yml
   ```
   Вставьте содержимое файла `update.yml` из этой папки и нажмите **Commit changes**.
5. Разрешите боту делать коммиты: **Settings → Actions → General → Workflow permissions**
   → выберите **Read and write permissions** → **Save**.
6. Проверьте работу: вкладка **Actions → Update IPTV playlist → Run workflow → Run workflow**.
   Через 1–2 минуты запуск должен стать зелёным; в логе шага «Rebuild playlist» будут строки `ok <канал>`.
7. Готовая ссылка для ТВ (замените логин и имя репозитория):
   ```
   https://raw.githubusercontent.com/<логин>/<репозиторий>/main/personal.m3u
   ```
   Откройте её в браузере — должен начаться текст с `#EXTM3U`.
   Добавьте её в TiviMate / OTT Navigator как плейлист по URL.
   Ссылка без токенов: `.../main/personal_no_tokens.m3u`.

## Важные нюансы

- **Расписание**: GitHub запускает workflow каждые 6 часов, но может задерживать запуск на 5–30 минут — для токенов на 7 дней это не критично.
- **Активность репозитория**: GitHub отключает расписания после 60 дней без коммитов, но здесь бот коммитит обновлённые токены почти при каждом запуске, так что расписание не отключится.
- **Как обходится гео-блокировка**: workflow запускает `ci_update.py` — он скачивает свежие списки бесплатных российских HTTP-прокси (proxyscrape, proxy-list.download, proxifly RU, geonode + несколько запасных), проверяет их и обновляет через прокси Rutube (ТНТ, Пятница!, ТВ-3, Суббота!, ТНТ4) и ОТР (webcaster). Статические ссылки проверяются напрямую.
- **Важно про mediavitrina (Пятый, СТС, РЕН ТВ, Домашний, Карусель, Че, ТВ Центр)**: токены, полученные через прокси, не работают с IP пользователя (плеер получает 409 Conflict), поэтому GitHub Actions эти 7 каналов НЕ обновляет — оставляет прежние ссылки. Их обновляет локальный скрипт `update_and_push.py` на ПК пользователя (российский IP): он пересобирает плейлист и пушит свежие `personal.m3u` / `personal_no_tokens.m3u` в репозиторий (задача Планировщика Windows `IPTV Playlist AutoUpdate` каждые 6 часов). ПК должен включаться хотя бы раз в 7 дней (срок жизни токенов mediavitrina).
- **Публичность**: репозиторий публичный, ссылку на него видит любой, у кого есть URL. Ничего секретного в плейлисте нет — только публичные потоки каналов.
- Если поменяете имя ветки (по умолчанию `main`) — поправьте её в raw-ссылке.
