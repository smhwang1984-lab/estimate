"""두 PC 동시 업로드 e2e (v1.10.0). venv에 fastapi·uvicorn 필요:  python tests/e2e_merge_sync.py

 PC A = 이 프로세스의 실제 SyncManager, PC B = 서버에 직접 쓰는 가짜 PC."""
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8133
tmp = tempfile.mkdtemp(prefix="est_e2e_")
os.environ["LOCALAPPDATA"] = os.path.join(tmp, "local")   # 위치 쪽지를 실제 PC 설정과 분리
sys.path.insert(0, ROOT)

import tkinter as tk  # noqa: E402

from estimate_app.core import datastore, library, remote  # noqa: E402
from estimate_app.core.model import create_blank_item, has_item_data  # noqa: E402
import estimate_app.ui.sync as sync_mod  # noqa: E402

env = dict(os.environ, ESTIMATE_DATA_DIR=os.path.join(tmp, "srv"), ESTIMATE_ALLOWED_CIDRS="127.0.0.1/32",
           ESTIMATE_BACKUP_ENABLED="0")
os.makedirs(env["ESTIMATE_DATA_DIR"], exist_ok=True)
server = subprocess.Popen([sys.executable, "-m", "uvicorn", "estimate_server.app:app", "--port", str(PORT)],
                          cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
BASE = f"http://127.0.0.1:{PORT}"
fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        fails.append(name)


class StubApp:
    def __init__(self, root):
        self.root = root
        self.data = []
        self.new_items = []
        self.library_current = None
        self.open_popups = {}
        self.selected_nos = set()
        self.last_deleted = []
        self.settings_window = None
        self.settings_loading = False
        self.settings_load_error = None
        self.data_state = {}
        self.notices = []
        self.status = None
        self.sync = sync_mod.SyncManager(self)

    def can_edit(self): return True
    def update_edit_ui(self): pass
    def update_summary_text(self): pass
    def hide_notice(self, repaint=True): pass
    def refresh_table(self, *a): pass
    def set_sync_status(self, text, level="idle"): self.status = text
    def show_notice(self, text, level="info", actions=None, auto_hide=False): self.notices.append(text)

    def library_dirty(self):
        c = self.library_current
        return bool(c) and library.content_signature(self.data) != c.get("sig")

    def set_library_current(self, entry):
        if not entry:
            self.library_current = None
        else:
            entry = dict(entry)
            entry["sig"] = library.content_signature(self.data)
            self.library_current = entry
        self.sync.reset_baseline()

    def save_session(self, sync=True):
        if sync:
            self.sync.schedule_push()

    def load_shared(self):
        path = library.entry_path("견적")
        payload, error = library.load_entry(path)
        assert not error, error
        self.data = payload["items"]
        self.set_library_current({"title": "견적", "path": path, "mtime": payload["mtime"]})


def pump(root, cond, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.03)
    return False


def card(no, uid, **extra):
    item = create_blank_item(no)
    item.update({"uid": uid, "part_no": f"P-{no}", "material": "SUS", "qty": 1, **extra})
    return item


def server_items():
    body, _ = remote.get_estimate(BASE, "견적")
    return body["payload"]["items"], body["mtime"]


try:
    for _ in range(100):
        if remote.probe(BASE) == "":
            break
        time.sleep(0.1)
    check("server up", remote.probe(BASE) == "")
    datastore.save_location(BASE, True)
    root = tk.Tk()
    root.withdraw()
    app = StubApp(root)

    # 시작 상태: 서버에 카드 a, b
    seed = {"title": "견적", "items": [card(1, "a"), card(2, "b")]}
    _, err = remote.put_estimate(BASE, "견적", seed, None, "seed")
    check("seed saved", err is None, err)
    app.load_shared()
    app.sync.start()
    pump(root, lambda: app.sync.connected, 10)
    check("A connected", app.sync.connected is True)

    # ---- 시나리오 1: 신규 동시 업로드, 번호 충돌 ----
    app.data.append(card(3, "A1"))
    app.data.append(card(4, "A2"))
    # B가 먼저 같은 번호(3,4)로 덧붙인다 — A가 알기 전에.
    _, err = remote.append_estimate(BASE, "견적", [card(3, "B1"), card(4, "B2")], "B")
    check("B appended first", err is None, err)
    app.save_session()   # A의 800ms 자동 저장 예약
    ok = pump(root, lambda: not app.library_dirty() and not app.sync.push_running and
              len(server_items()[0]) == 6, 20)
    items, _ = server_items()
    check("scenario1 server has all 6", len(items) == 6, [i["uid"] for i in items])
    check("scenario1 uids", {i["uid"] for i in items} == {"a", "b", "A1", "A2", "B1", "B2"})
    nos = [i["no"] for i in items]
    check("scenario1 numbers unique", len(set(nos)) == 6, nos)
    ids_a = sorted(i["uid"] for i in app.data if has_item_data(i))
    check("scenario1 A screen has all 6", ids_a == sorted({"a", "b", "A1", "A2", "B1", "B2"}), ids_a)
    check("scenario1 A in sync (not dirty)", not app.library_dirty())
    check("scenario1 notice mentions renumber", any("번호" in n for n in app.notices), app.notices)

    # ---- 시나리오 2: 같은 카드의 다른 칸 동시 수정 → 자동 병합 ----
    _, mtime = server_items()
    body, _ = remote.get_estimate(BASE, "견적")
    payload = body["payload"]
    for it in payload["items"]:
        if it["uid"] == "a":
            it["qty"] = 12            # B: qty 수정
    _, err = remote.put_estimate(BASE, "견적", payload, body["mtime"], "B")
    check("B edited qty", err is None, err)
    for it in app.data:
        if it["uid"] == "a":
            it["material"] = "SUS316"   # A: material 수정 (B의 변경을 아직 모름)
    app.save_session()
    pump(root, lambda: not app.library_dirty() and not app.sync.push_running, 20)
    items, _ = server_items()
    a = [i for i in items if i["uid"] == "a"][0]
    check("scenario2 merged on server", a["qty"] == 12 and a["material"] == "SUS316", (a["qty"], a["material"]))
    a_local = [i for i in app.data if i["uid"] == "a"][0]
    check("scenario2 A screen merged", a_local["qty"] == 12 and a_local["material"] == "SUS316")

    # ---- 시나리오 3: 같은 칸 충돌 → 묻는다 ----
    asked = {}

    def fake_dialog(_app, conflicts, who):
        asked["conflicts"] = conflicts
        return {(c["uid"], f["key"]): "mine" for c in conflicts for f in c["fields"]}
    sync_mod.ask_merge_choices = fake_dialog
    body, _ = remote.get_estimate(BASE, "견적")
    payload = body["payload"]
    for it in payload["items"]:
        if it["uid"] == "b":
            it["material"] = "ALU"
    remote.put_estimate(BASE, "견적", payload, body["mtime"], "B")
    for it in app.data:
        if it["uid"] == "b":
            it["material"] = "SUS304"
    app.save_session()
    pump(root, lambda: "conflicts" in asked, 20)
    check("scenario3 user was asked", "conflicts" in asked)
    pump(root, lambda: not app.library_dirty() and not app.sync.push_running, 20)
    items, _ = server_items()
    b = [i for i in items if i["uid"] == "b"][0]
    check("scenario3 chosen 'mine' saved", b["material"] == "SUS304", b["material"])

    # ---- 시나리오 4: '나중에' → 서버 값을 건드리지 않는다 ----
    asked.clear()
    sync_mod.ask_merge_choices = lambda *_a: (asked.setdefault("later", True) and None)
    body, _ = remote.get_estimate(BASE, "견적")
    payload = body["payload"]
    for it in payload["items"]:
        if it["uid"] == "b":
            it["material"] = "TI"
    remote.put_estimate(BASE, "견적", payload, body["mtime"], "B")
    for it in app.data:
        if it["uid"] == "b":
            it["material"] = "CU"
    app.save_session()
    pump(root, lambda: asked.get("later") and app.sync.conflict, 20)
    items, _ = server_items()
    b = [i for i in items if i["uid"] == "b"][0]
    check("scenario4 later keeps server value", b["material"] == "TI", b["material"])
    check("scenario4 A keeps my edit locally", [i for i in app.data if i["uid"] == "b"][0]["material"] == "CU")
    check("scenario4 conflict state", app.sync.conflict is True)

    # ---- 시나리오 5: 입력창이 열려 있으면 닫힌 뒤에 합친다 ----
    app.sync.conflict = False
    app.sync.request_merge  # noqa
    sync_mod.ask_merge_choices = lambda a, c, w: {(x["uid"], f["key"]): "theirs" for x in c for f in x["fields"]}
    app.open_popups = {("card", 1): object()}
    _, err = remote.append_estimate(BASE, "견적", [card(40, "B3")], "B")
    pump(root, lambda: app.sync.merge_waiting or True, 1)
    app.save_session()
    pump(root, lambda: app.sync.merge_waiting, 20)
    check("scenario5 waits while popup open", app.sync.merge_waiting is True)
    app.open_popups = {}
    pump(root, lambda: not app.library_dirty() and not app.sync.push_running and not app.sync.merge_waiting, 20)
    items, _ = server_items()
    check("scenario5 B3 reached A after popup closed", any(i["uid"] == "B3" for i in app.data))
    check("scenario5 server consistent", len({i["uid"] for i in items}) == len(items))
finally:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(server.pid)], capture_output=True)

print("\nFAILED:" if fails else "\nALL PASSED", fails)
sys.exit(1 if fails else 0)
