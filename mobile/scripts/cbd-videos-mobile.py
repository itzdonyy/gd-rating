#!/usr/bin/env python3
"""
Ссылки на видео для ВСЕХ рекордов всех игроков МОБИЛЬНОГО CoreBoard -> mobile/cbd/cbd_videos_mobile.json:

  {"users": {
    "<ID CoreBoard>": [
      "ник на CoreBoard",
      ["Название уровня как на CoreBoard", процент, "ссылка"],
      ...
    ],
    ...
  }}

Шаги:
  1. coreboard-parse.py all -> cbd.json (оба топа мобильной доски: /mobile/board и /mobile/board/rc, игроки склеены);
  2. ID игрока на WML берётся из mobile/coreboard_id_map.json (поле gdr_id; его ведёт mobile-rating.py --check-cbd,
     а ники, которые на WML пишутся иначе, дописываются в карту руками); игрок без ID пропускается;
  3. для каждого рекорда: если в уже лежащем cbd_videos_mobile.json есть тот же игрок + уровень + ПРОЦЕНТ, берётся его
     ссылка (в том числе вписанная вручную: скрипт её не трогает); если процент изменился или рекорда не было,
     ссылка ищется заново ТОЛЬКО среди записей WML; не нашлась - "";
  4. с --commit коммитит и пушит cbd/cbd_videos_mobile.json.

Как ищем на WML: у WML нет API. list_wml.py один раз обходит страницы топ-300 уровней и отдаёт ВСЕ записи, дальше поиск идёт
у нас в памяти. Уровни сопоставляются так же, как в mobile-rating.py: по игровому ID уровня (gd_id), иначе через
levels.LevelIndex (levels_mobile.json + level_aliases.json, с учётом места уровня на WML). Страницы WML лежат в общем
кеше wmlcache.json и считаются свежими 15 минут: после mobile-rating.py или mobile-levels.py они не качаются заново.
Лимита времени и кеша «не нашли» нет: повторный поиск ничего не стоит.

  python mobile/scripts/cbd-videos-mobile.py [--commit]
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                      # mobile/
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import levels as levelsearch  # noqa: E402
import lists_core as L        # noqa: E402
import wml as site            # noqa: E402

OUT_FILE = ROOT / "cbd" / "cbd_videos_mobile.json"
CBD_FILE = HERE / "cbd.json"                          # его делает coreboard-parse.py all
MISSING_FILE = HERE / "cbd-videos-mobile-missing.txt"   # записи без ссылки и ПОЧЕМУ (для отладки)

ap = argparse.ArgumentParser()
ap.add_argument("--commit", action="store_true")
args = ap.parse_args()


def git(*a, check=True):
    r = subprocess.run(["git", *a], cwd=ROOT, text=True, capture_output=True)
    if check and r.returncode != 0:
        sys.exit(f"git {' '.join(a)} не удался:\n{r.stdout}{r.stderr}")
    return r


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return default


def fmt_pct(x):
    x = float(x)
    return int(x) if x == int(x) else x


def lvl_key(name):
    return levelsearch.normalize(name)


def load_existing():
    """cbd_videos_mobile.json -> {ключ игрока: {(уровень, процент): ссылка}}."""
    users = (read_json(OUT_FILE, {}) or {}).get("users", {})
    out = {}
    for key, rows in users.items():
        m = out.setdefault(str(key), {})
        for r in rows:
            if isinstance(r, list) and len(r) >= 3 and r[2]:
                m[(lvl_key(r[0]), fmt_pct(r[1]))] = str(r[2])
    return out


def key_order(item):
    key = item[0]
    return (0, int(key), "") if key.isdigit() else (1, 0, key)


def save_users(users):
    """users: {ID CoreBoard: (ник, [[уровень, процент, ссылка], ...])}. Ник пишется первой строкой над рекордами."""
    items = sorted(users.items(), key=key_order)
    lines = ['{', '  "users": {']
    for i, (key, (nick, rows)) in enumerate(items):
        lines.append(f'    {json.dumps(key, ensure_ascii=False)}: [')
        entries = [nick] + rows
        for j, r in enumerate(entries):
            lines.append(f'      {json.dumps(r, ensure_ascii=False)}' + ("," if j < len(entries) - 1 else ""))
        lines.append("    ]" + ("," if i < len(items) - 1 else ""))
    lines += ['  }', '}', '']
    OUT_FILE.parent.mkdir(exist_ok=True)
    tmp = OUT_FILE.with_suffix(".json.tmp")
    tmp.write_text("\n".join(lines), "utf-8")
    os.replace(tmp, OUT_FILE)


def commit_and_push(message):
    git("config", "user.name", os.environ.get("GIT_AUTHOR_NAME", "github-actions[bot]"))
    git("config", "user.email", os.environ.get("GIT_AUTHOR_EMAIL", "41898282+github-actions[bot]@users.noreply.github.com"))
    git("add", str(OUT_FILE.relative_to(ROOT)))
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print("Нечего коммитить: файл не изменился.")
        return
    git("commit", "-m", message)
    for attempt in range(1, 4):  # параллельно может пушить другой workflow
        git("pull", "--rebase", "--autostash", check=False)
        r = git("push", check=False)
        if r.returncode == 0:
            print("Запушено.")
            return
        print(f"push не прошёл (попытка {attempt}/3): {r.stderr.strip()}")
    sys.exit("Не удалось запушить за 3 попытки. Коммит остался локально.")


def build_level_index():
    """levels_mobile.json + level_aliases.json -> (LevelIndex, {игровой ID уровня: ключ уровня}). Как в mobile-rating.py."""
    levels_data = read_json(ROOT / "levels_mobile.json", {}).get("levels")
    if not levels_data:
        sys.exit("Нет mobile/levels_mobile.json (или он пустой). Сначала запусти mobile-levels.py.")
    index = levelsearch.LevelIndex()
    index.add_tp(levels_data)
    for wml_name, cb_name in (read_json(ROOT / "level_aliases.json", {}) or {}).items():
        key = index.find(cb_name)
        if key is None:
            print(f"  level_aliases.json: уровня {cb_name!r} нет в levels_mobile.json, алиас {wml_name!r} пропускаю")
        else:
            index.add_alias(wml_name, key)
    gd_key = {str(e["gd_id"]): str(k) for k, e in levels_data.items() if isinstance(e, dict) and e.get("gd_id")}
    return index, gd_key


def load_wml(index, gd_key):
    """Один обход WML -> {(WML-ID игрока, ключ уровня): [(процент, видео), ...]}."""
    src = L.get("wml")
    if src is None or not L.is_enabled(src):
        sys.exit("Лист wml не подключён или выключен (GL_LISTS_OFF). Останавливаюсь.")
    data = src.fetch(L.JsonStore(str(HERE / "wmlcache.json")))
    if not data:
        sys.exit("WML недоступен или скачался не весь. Останавливаюсь, файл не трогаю.")
    recs, found = {}, {}
    for r in data["records"]:
        k = gd_key.get(str(r["i"])) if r.get("i") else None
        if k is None:  # нет игрового ID уровня: ищем по названию и месту на WML (так различаются одинаковые названия)
            fk = (r["l"], r.get("pl"))
            if fk not in found:
                found[fk] = index.find(r["l"], r.get("pl"))
            k = found[fk]
        if k is None:
            continue
        recs.setdefault((str(r["a"]), k), []).append((float(r["p"]), r.get("v") or ""))
    return recs


def main():
    start = os.path.getmtime(CBD_FILE) if CBD_FILE.exists() else 0
    r = subprocess.run([sys.executable, str(HERE / "coreboard-parse.py"), "all"], cwd=HERE)
    if r.returncode != 0:
        sys.exit("coreboard-parse.py завершился с ошибкой.")
    if not CBD_FILE.exists() or os.path.getmtime(CBD_FILE) <= start:
        sys.exit("coreboard-parse.py не обновил cbd.json (страницы не разобрались?). Останавливаюсь.")
    rows = json.loads(CBD_FILE.read_text("utf-8"))
    if not rows:
        sys.exit("cbd.json пустой. Останавливаюсь.")

    # coreboard_id_map.json: {ID CoreBoard: {"nick": ник на CoreBoard, "gdr_id": ID аккаунта на WML}}
    id_map = read_json(ROOT / "coreboard_id_map.json", {})
    nick_key = {}
    for k, v in id_map.items():
        if isinstance(v, dict) and v.get("nick"):
            nick_key.setdefault(levelsearch.normalize(v["nick"]), str(k))

    existing = load_existing()
    index, gd_key = build_level_index()

    players = []  # (ID CoreBoard, ID на WML или None, [(название, процент)], ник)
    no_id = []
    for row in rows:
        by_nick = nick_key.get(levelsearch.normalize(row["name"]))
        key = str(row.get("id") or by_nick or "")
        if not key:
            no_id.append(row["name"])
            continue
        entry = id_map.get(key) if row.get("id") else None
        if not isinstance(entry, dict):
            entry = id_map.get(by_nick) if by_nick else None
        wml_id = str((entry or {}).get("gdr_id") or "").strip()
        recs = [(r["level"], fmt_pct(r["percent"])) for r in row["records"]]
        players.append((key, wml_id or None, recs, row["name"]))

    if no_id:
        print(f"ВНИМАНИЕ: нет ID CoreBoard у {len(no_id)} игроков, пропущены: {', '.join(no_id[:10])}")

    # Шаг 1: какие рекорды надо искать (ссылки, которые уже есть, не трогаем)
    reasons = {}  # (ключ игрока, уровень, процент) -> почему ссылки нет
    todo = []     # (ключ записи, WML-ID, ключ уровня, процент)
    for key, wml_id, recs, _nick in players:
        old = existing.get(key, {})
        for level, pct in recs:
            if (lvl_key(level), pct) in old:
                continue  # рекорд не изменился: ссылка (в том числе ручная) остаётся
            rk = (key, lvl_key(level), pct)
            if not wml_id:
                reasons[rk] = "нет WML-ID игрока в coreboard_id_map.json (gdr_id пустой: впиши руками или запусти mobile-rating.py --check-cbd)"
                continue
            level_key = index.find(level)
            if level_key is None:
                reasons[rk] = "название уровня не найдено в levels_mobile.json (опечатка, новый уровень или нужен алиас)"
                continue
            todo.append((rk, wml_id, level_key, pct))

    # Шаг 2: один обход WML (только если есть что искать) и поиск совпадений в памяти
    found = {}  # (ключ игрока, уровень, процент) -> ссылка
    if todo:
        wml_recs = load_wml(index, gd_key)
        for rk, wml_id, level_key, pct in todo:
            mine = wml_recs.get((wml_id, level_key), [])
            if not mine:
                reasons[rk] = f"на WML у игрока {wml_id} нет рекорда на этом уровне (или уровень вне топ-{site.LEVELS_TOP})"
                continue
            same = [video for p, video in mine if abs(p - float(pct)) < 1e-9]
            if not same:
                reasons[rk] = "на WML этот уровень с другим процентом: " + ", ".join(f"{fmt_pct(p)}%" for p, _v in mine)
                continue
            video = next((v for v in same if v), "")
            if video:
                found[rk] = site.normalize_link(video)
            else:
                reasons[rk] = "рекорд на WML есть, но без видео"
    else:
        print("Искать нечего: все рекорды уже со ссылками или без WML-ID. На WML не ходим.")

    if args.commit:  # забираем чужие правки (ручные ссылки), пока мы искали
        git("pull", "--rebase", "--autostash", check=False)
    existing = load_existing()

    users = {}
    for key, _wml, recs, nick in players:
        old = existing.get(key, {})
        out = []
        for level, pct in recs:
            link = old.get((lvl_key(level), pct)) or found.get((key, lvl_key(level), pct), "")
            out.append([level, pct, link])
        users[key] = (nick, out)
    save_users(users)
    missing_lines = []
    for key, (nick, out) in users.items():
        for level, pct, link in out:
            if not link:
                why = reasons.get((key, lvl_key(level), pct), "причина неизвестна")
                missing_lines.append(f"{key} | {nick} | {level} | {pct}% | {why}")
    MISSING_FILE.write_text("\n".join(missing_lines) + ("\n" if missing_lines else ""), "utf-8")
    with_link = sum(1 for _n, v in users.values() for r in v if r[2])
    total = sum(len(v) for _n, v in users.values())
    print(f"Игроков {len(users)}, записей {total}, со ссылкой {with_link}; искали {len(todo)}, найдено {len(found)}")
    print(f"Записей без ссылки {len(missing_lines)}: причины в {MISSING_FILE.name}")
    if args.commit:
        commit_and_push(f"cbd_videos_mobile: {with_link}/{total} ссылок, найдено новых {len(found)} (авто)")


main()
