"""카드 단위 3-way 병합(v1.10.0). 여러 PC가 같은 견적을 동시에 고쳐도 서로의 변경을 잃지 않게 한다.

세 벌을 비교한다.

    base    내가 마지막으로 서버와 맞춘 카드들
    mine    지금 내 화면의 카드들
    theirs  서버의 지금 카드들

카드는 `uid`로 짝을 짓는다(`no`는 PC마다 겹칠 수 있어 식별자가 아니다). 규칙:

    나만 추가 / 남만 추가        둘 다 남긴다
    한쪽만 수정                  수정한 쪽을 쓴다
    같은 카드의 다른 칸을 수정    칸 단위로 합친다
    같은 칸을 서로 다르게 수정    충돌 — 사용자가 고른다
    한쪽 삭제, 다른 쪽 미수정     삭제
    한쪽 삭제, 다른 쪽 수정       충돌 — 사용자가 고른다

충돌 칸의 기본값은 서버(theirs) 쪽이다. 사용자가 고르기 전까지 어느 쪽도 지우지 않는다.
이 모듈은 화면과 서버를 모른다(헤드리스로 검증된다).
"""

from copy import deepcopy

from .model import has_item_data

# 카드 내용이 아닌 칸. `no`·`order_key`는 합치면서 다시 매기고, 나머지는 화면 배지다.
IGNORED_KEYS = ("uid", "no", "order_key", "save_pending", "is_new_registration")

KIND_FIELDS = "fields"
KIND_MINE_DELETED = "mine_deleted"
KIND_THEIRS_DELETED = "theirs_deleted"

_MISSING = object()


def _live(items):
    """저장 대상(내용이 있고 uid가 있는 카드)만, uid로 찾을 수 있게."""
    return {item["uid"]: item for item in items if item.get("uid") and has_item_data(item)}


def _same(a, b):
    if a is _MISSING or b is _MISSING:
        return a is b
    return a == b


def _fields(a, b, c=None):
    keys = []
    for item in (a, b, c):
        if item:
            for key in item:
                if key not in IGNORED_KEYS and key not in keys:
                    keys.append(key)
    return keys


def _get(item, key):
    return item.get(key, _MISSING) if item else _MISSING


def item_label(item):
    if str(item.get("part_no") or "").strip():
        return f"품번 {str(item['part_no']).strip()}"
    if str(item.get("part_name") or "").strip():
        return f"품명 {str(item['part_name']).strip()}"
    return f"NO.{item.get('no')}"


def same_content(a, b):
    return all(_same(_get(a, key), _get(b, key)) for key in _fields(a, b))


class MergeResult:
    def __init__(self):
        self.items = []          # 충돌 칸은 서버 값으로 채운 병합 결과(삭제 충돌은 기본 처리 적용)
        self.conflicts = []
        self.mine = {}
        self.theirs = {}
        self.added_from_mine = []    # theirs에 없던 내 카드의 uid
        self.merged_fields = 0       # 양쪽이 고쳤지만 칸이 달라 자동으로 합친 카드 수
        self.taken_from_theirs = 0   # 서버에서 새로 받은 변경(추가·수정·삭제) 카드 수


def three_way(base_items, mine_items, theirs_items):
    base, mine, theirs = _live(base_items), _live(mine_items), _live(theirs_items)
    result = MergeResult()
    result.mine, result.theirs = mine, theirs
    merged = {}
    order = [item["uid"] for item in theirs_items if item.get("uid") in theirs]
    seen = set(order)

    for uid in list(mine):
        if uid not in seen:
            order.append(uid)
            seen.add(uid)
    for uid in base:
        if uid not in seen:
            order.append(uid)
            seen.add(uid)

    for uid in order:
        b, m, t = base.get(uid), mine.get(uid), theirs.get(uid)
        if m is None and t is None:
            continue
        if b is None:
            if m is not None and t is None:
                merged[uid] = deepcopy(m)
                result.added_from_mine.append(uid)
            elif t is not None and m is None:
                merged[uid] = deepcopy(t)
                result.taken_from_theirs += 1
            else:
                merged[uid] = _merge_fields(uid, {}, m, t, result)
            continue
        if m is None:   # 내가 지웠다
            if same_content(t, b):
                continue
            merged[uid] = deepcopy(t)
            result.conflicts.append({"uid": uid, "label": item_label(t), "kind": KIND_MINE_DELETED,
                                     "fields": []})
            continue
        if t is None:   # 남이 지웠다
            result.taken_from_theirs += 1
            if same_content(m, b):
                continue
            result.conflicts.append({"uid": uid, "label": item_label(m), "kind": KIND_THEIRS_DELETED,
                                     "fields": []})
            continue
        merged[uid] = _merge_fields(uid, b, m, t, result)

    result.items = [merged[uid] for uid in order if uid in merged]
    return result


def _merge_fields(uid, b, m, t, result):
    out = deepcopy(t)
    conflict_fields = []
    took_mine = took_theirs = False
    for key in _fields(b, m, t):
        bv, mv, tv = _get(b, key), _get(m, key), _get(t, key)
        if _same(mv, tv):
            continue
        if _same(mv, bv):
            took_theirs = True
            continue
        if _same(tv, bv):
            took_mine = True
            _put(out, key, mv)
            continue
        conflict_fields.append({"key": key, "mine": None if mv is _MISSING else mv,
                                "theirs": None if tv is _MISSING else tv})
    if conflict_fields:
        result.conflicts.append({"uid": uid, "label": item_label(m), "kind": KIND_FIELDS,
                                 "fields": conflict_fields})
    elif took_mine and took_theirs:
        result.merged_fields += 1
    if took_theirs or conflict_fields:
        result.taken_from_theirs += 1
    return out


def _put(item, key, value):
    if value is _MISSING:
        item.pop(key, None)
    else:
        item[key] = deepcopy(value)


def finalize(result, choices=None):
    """충돌 선택을 적용하고, 겹치는 번호를 다시 매겨 (카드 목록, 바뀐 번호 목록)을 돌려준다.

    choices: {(uid, 칸): "mine"|"theirs"} 와 {uid: "mine"|"theirs"}(삭제 충돌). 없는 선택은 서버 쪽.
    바뀐 번호 목록: [{"uid", "old", "new"}] — 내 카드가 서버의 카드와 같은 번호를 쓰고 있을 때만.
    """
    choices = choices or {}
    items = {item["uid"]: item for item in result.items}
    order = [item["uid"] for item in result.items]
    added = list(result.added_from_mine)
    for conflict in result.conflicts:
        uid = conflict["uid"]
        if conflict["kind"] == KIND_FIELDS:
            for field in conflict["fields"]:
                if choices.get((uid, field["key"])) == "mine":
                    if field["mine"] is None and field["key"] not in result.mine[uid]:
                        items[uid].pop(field["key"], None)
                    else:
                        items[uid][field["key"]] = deepcopy(field["mine"])
        elif conflict["kind"] == KIND_MINE_DELETED:
            if choices.get(uid) == "mine":
                items.pop(uid, None)
                order.remove(uid)
        elif conflict["kind"] == KIND_THEIRS_DELETED:
            if choices.get(uid) == "mine":
                items[uid] = deepcopy(result.mine[uid])
                order.append(uid)
                added.append(uid)

    used = {items[uid].get("no") for uid in order if uid not in added}
    renumbered = []
    pending = sorted((uid for uid in added if uid in items),
                     key=lambda uid: (str(items[uid].get("added_at", "")), _num(items[uid].get("no"))))
    for uid in pending:
        item = items[uid]
        no = item.get("no")
        if no in used or not isinstance(no, int):
            top = max([n for n in used if isinstance(n, int)], default=0)
            item["no"] = top + 1
            if "order_key" in item:
                item["order_key"] = -item["no"]
            renumbered.append({"uid": uid, "old": no, "new": item["no"]})
        used.add(item["no"])
    return [items[uid] for uid in order], renumbered


def _num(value):
    return value if isinstance(value, (int, float)) else 0


def describe(result, renumbered=None):
    """병합 결과를 한 줄로. 알릴 것이 없으면 ''."""
    parts = []
    if result.added_from_mine:
        parts.append(f"내 신규 {len(result.added_from_mine)}건 추가")
    if result.taken_from_theirs:
        parts.append(f"서버 변경 {result.taken_from_theirs}건 반영")
    if result.merged_fields:
        parts.append(f"같은 카드의 다른 칸 {result.merged_fields}건 합침")
    text = " · ".join(parts)
    if renumbered:
        low, high = min(r["new"] for r in renumbered), max(r["new"] for r in renumbered)
        span = f"{low}" if low == high else f"{low}~{high}"
        text += f" (번호가 겹쳐 NO.{span}으로 바뀜)"
    return text
