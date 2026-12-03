"""Лист World Mobile List. Данные берутся со страниц УРОВНЕЙ (места 1..300). Топ игроков не качается; панель игрока
качается только для «first beaten by», которых нет в Records: там лежит ссылка на их прохождение.
Низкоуровневая работа с сайтом (запросы, разбор страницы) лежит в wml.py, здесь только описание листа."""
import time

from lists_core import PageSource, register
import wml as site

FIRST_TTL = 86400    # видео найдено: панель игрока перепроверяется раз в сутки
RETRY_TTL = 900      # видео нет: панель можно качать заново через 15 минут


class WML(PageSource):
    name = "wml"      # other_lists.wml, --src wml, --no-wml
    prefix = "wml"    # игрок без глобала получает ключ wml<id>
    tag = "WML"       # метка [WML] в рейтинге
    short = "wml"     # gdr_gl_wml.txt
    rev = 5           # ревизия: 5 = у «first beaten by» есть видео из панели игрока

    def display_nick(self, nick):
        return site.strip_clan(nick) or nick  # '[67] Kristage' -> 'Kristage'

    def first_video(self, store, pid, name, place, panels, log):
        """Ссылка на прохождение уровня из панели игрока или None. panels: уже скачанное в этом запуске."""
        key = f"lvl:first:{pid}"  # префикс lvl: нужен, чтобы fetch_levels не удалял эту запись из кеша

        def find(records):
            same = [r for r in records
                    if r["percent"] == 100 and r["video"] and site.normalize(r["level"]) == site.normalize(name)]
            exact = [r for r in same if r["place"] == place]
            if exact:
                return exact[0]["video"]
            # место могло сдвинуться между скачиваниями: берём по названию, только если вариант один
            return same[0]["video"] if len(same) == 1 else None

        if pid in panels:
            return find(panels[pid])

        old = store.get(key)
        if old:
            video, age = find(old["records"]), time.time() - old["at"]
            if age < (FIRST_TTL if video else RETRY_TTL):
                return video
        try:
            data = site.parse_panel(site.http_get(site.PLAYER_URL.format(id=pid)))
            if data is None:
                raise RuntimeError("панели игрока в ответе нет")
            records = data["records"]
            store.put(key, {"at": time.time(), "records": records})
        except Exception as e:  # noqa: BLE001
            log(f"  {self.name}: панель игрока {pid} не скачалась: {e}")
            records = old["records"] if old else []
        finally:
            time.sleep(self.pause)
        panels[pid] = records
        return find(records)

    def fetch(self, store, workers=3, log=print):
        """Для каждого из топ-300 уровней: все рекорды (в том числе прогресс) и «first beaten by» (100%, видео берётся
        из панели этого игрока, если его нет среди рекордов). В игроках только те, у кого есть хотя бы одна запись
        на этих уровнях. Запись хранит игровой ID уровня ("i") и место уровня на WML ("pl"), так что одинаковые
        названия не путаются."""
        levels = site.fetch_levels(store, workers=workers, pause=self.pause, log=log)
        if not levels:
            return None
        players, records, panels = {}, [], {}
        firsts = found = 0

        def add_player(pid, nick, cc):
            pl = players.setdefault(pid, {"n": nick, "r": None, "c": cc})
            if not pl.get("c") and cc:
                pl["c"] = cc

        for place in sorted(levels):
            lv, seen = levels[place], set()
            for pid, nick, cc, pct, video in lv["recs"]:
                pid = str(pid)
                if pid in seen:
                    continue
                seen.add(pid)
                add_player(pid, nick, cc)
                records.append({"a": pid, "l": lv["name"], "p": pct, "v": video or None, "i": lv.get("gd"), "pl": place})
            first = lv.get("first")
            if first and str(first[0]) not in seen:
                pid = str(first[0])
                add_player(pid, first[1], None)
                video = self.first_video(store, pid, lv["name"], place, panels, log)
                firsts += 1
                found += bool(video)
                records.append({"a": pid, "l": lv["name"], "p": 100, "v": video, "i": lv.get("gd"), "pl": place})
                if firsts % 25 == 0:
                    store.save()
        store.save()
        log(f"  {self.name}: уровней {len(levels)}, игроков {len(players)}, записей {len(records)}, "
            f"видео у first beaten by {found}/{firsts}")
        return {"players": players, "records": records}


register(WML())
