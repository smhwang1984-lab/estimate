"""카드 병합(core/merge.py) 테스트. 저장소 루트에서:  python -m pytest tests -q"""

from copy import deepcopy

from estimate_app.core import merge


def card(no, uid, **extra):
    base = {"no": no, "uid": uid, "part_no": f"P-{no}", "material": "SUS", "qty": 1,
            "added_at": f"2026-01-01 00:00:{no:02d}", "save_pending": False}
    base.update(extra)
    return base


def run(base, mine, theirs, choices=None):
    result = merge.three_way(base, mine, theirs)
    items, renumbered = merge.finalize(result, choices)
    return result, items, renumbered


def by_uid(items):
    return {i["uid"]: i for i in items}


def test_both_add_new_items_with_same_numbers():
    base = [card(1, "a")]
    mine = base + [card(2, "m1"), card(3, "m2")]
    theirs = base + [card(2, "t1"), card(3, "t2")]
    result, items, renumbered = run(base, mine, theirs)
    assert not result.conflicts
    assert [i["uid"] for i in items] == ["a", "t1", "t2", "m1", "m2"]
    assert [i["no"] for i in items] == [1, 2, 3, 4, 5]
    assert [(r["old"], r["new"]) for r in renumbered] == [(2, 4), (3, 5)]


def test_my_numbers_kept_when_no_collision():
    base = [card(1, "a")]
    mine = base + [card(5, "m1")]
    theirs = base + [card(2, "t1")]
    _, items, renumbered = run(base, mine, theirs)
    assert renumbered == [] and by_uid(items)["m1"]["no"] == 5


def test_renumber_keeps_order_key_in_step():
    mine = [card(1, "m1", order_key=-1)]
    theirs = [card(1, "t1", order_key=-1)]
    _, items, _ = run([], mine, theirs)
    moved = by_uid(items)["m1"]
    assert moved["no"] == 2 and moved["order_key"] == -2


def test_different_fields_of_same_card_merge():
    base = [card(1, "a")]
    mine = [card(1, "a", material="SUS316")]
    theirs = [card(1, "a", qty=12)]
    result, items, _ = run(base, mine, theirs)
    assert not result.conflicts
    assert by_uid(items)["a"]["material"] == "SUS316" and by_uid(items)["a"]["qty"] == 12
    assert result.merged_fields == 1


def test_same_field_conflict_defaults_to_theirs_then_user_choice():
    base = [card(1, "a")]
    mine = [card(1, "a", material="SUS316", qty=5)]
    theirs = [card(1, "a", material="SUS304", qty=5)]
    result, items, _ = run(base, mine, theirs)
    assert [(c["uid"], [f["key"] for f in c["fields"]]) for c in result.conflicts] == [("a", ["material"])]
    assert by_uid(items)["a"]["material"] == "SUS304"
    _, items, _ = run(base, mine, theirs, {("a", "material"): "mine"})
    assert by_uid(items)["a"]["material"] == "SUS316"


def test_one_side_edit_wins_without_conflict():
    base = [card(1, "a"), card(2, "b")]
    mine = [card(1, "a", qty=9), card(2, "b")]
    theirs = [card(1, "a"), card(2, "b", qty=7)]
    result, items, _ = run(base, mine, theirs)
    assert not result.conflicts
    assert by_uid(items)["a"]["qty"] == 9 and by_uid(items)["b"]["qty"] == 7


def test_delete_unchanged_is_applied_from_either_side():
    base = [card(1, "a"), card(2, "b")]
    result, items, _ = run(base, [card(1, "a")], base)
    assert [i["uid"] for i in items] == ["a"] and not result.conflicts
    result, items, _ = run(base, base, [card(2, "b")])
    assert [i["uid"] for i in items] == ["b"] and not result.conflicts


def test_delete_vs_edit_is_a_conflict_both_directions():
    base = [card(1, "a")]
    result, items, _ = run(base, [], [card(1, "a", qty=3)])
    assert result.conflicts[0]["kind"] == merge.KIND_MINE_DELETED
    assert [i["uid"] for i in items] == ["a"]
    _, items, _ = run(base, [], [card(1, "a", qty=3)], {"a": "mine"})
    assert items == []
    result, items, _ = run(base, [card(1, "a", qty=3)], [])
    assert result.conflicts[0]["kind"] == merge.KIND_THEIRS_DELETED
    assert items == []
    _, items, _ = run(base, [card(1, "a", qty=3)], [], {"a": "mine"})
    assert [i["uid"] for i in items] == ["a"] and items[0]["qty"] == 3


def test_inputs_are_not_mutated():
    base = [card(1, "a")]
    mine = [card(1, "a", material="X"), card(2, "m")]
    theirs = [card(1, "a", material="Y"), card(2, "t")]
    snap = deepcopy((base, mine, theirs))
    run(base, mine, theirs, {("a", "material"): "mine"})
    assert (base, mine, theirs) == snap


def test_screen_only_flags_are_ignored():
    base = [card(1, "a")]
    mine = [card(1, "a", save_pending=True, is_new_registration=True)]
    result, _, _ = run(base, mine, [card(1, "a")])
    assert not result.conflicts


def test_same_uid_on_both_sides_does_not_duplicate():
    both = [card(1, "n")]
    result, items, renumbered = run([], both, both)
    assert [i["uid"] for i in items] == ["n"] and renumbered == [] and not result.conflicts


def test_legacy_uid_is_stable_across_pcs():
    from estimate_app.core.model import legacy_uid
    a = {"no": 7, "added_at": "2026-01-01 10:00:00"}
    b = {"no": 7, "added_at": "2026-01-01 10:00:00", "part_no": "다르게 고침"}
    assert legacy_uid(a) == legacy_uid(b)
    assert legacy_uid(a) != legacy_uid({"no": 8, "added_at": "2026-01-01 10:00:00"})
