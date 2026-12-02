"""동시 수정 충돌 선택 창 (v1.10.0).

여러 PC가 같은 견적을 고쳤을 때 자동으로 합쳐지지 않는 것(같은 카드의 같은 칸을 서로 다르게 고침,
한쪽이 지운 카드를 다른 쪽이 고침)만 여기서 고른다. 나머지 변경은 이미 자동으로 합쳐져 있다.
어느 쪽도 고르기 전에는 지우지 않는다 — 기본 선택은 서버 쪽이고, [나중에]를 누르면 아무것도 바꾸지 않는다.
"""

import tkinter as tk
from tkinter import ttk

from ..core import merge

_LABELS = {
    "part_no": "품번", "part_name": "품명", "model": "기종", "comment": "Comment", "possible": "가능여부",
    "qty": "Qty", "material": "소재", "heat_treat": "열처리", "hrc_min": "HRC 최소", "hrc_max": "HRC 최대",
    "size": "사이즈", "weight": "무게", "created_at": "등록일", "added_at": "추가 시각",
    "m_5axis": "5축", "m_4axis": "4축", "m_3axis": "3축", "m_lathe": "선반", "m_general": "범용",
    "m_finish": "마무리", "m_cmm": "측정", "m_grind": "연삭", "m_jig": "지그", "m_prog": "프로그램",
}


def _show(value):
    if value is None or value == "":
        return "(비어 있음)"
    if value is True:
        return "예"
    if value is False:
        return "아니오"
    return str(value)


def ask_merge_choices(app, conflicts, other_name="다른 PC"):
    """충돌 선택을 받는다. 확인하면 {(uid, 칸): "mine"|"theirs", uid: ...} 사전, [나중에]/닫기면 None."""
    dialog = tk.Toplevel(app.root)
    dialog.title("같은 항목을 동시에 수정했습니다")
    dialog.transient(app.root)
    dialog.geometry("760x520")
    dialog.minsize(620, 360)
    dialog.configure(bg=app.theme.color("bg"))
    frame = ttk.Frame(dialog, padding=14)
    frame.pack(fill=tk.BOTH, expand=True)

    ttk.Label(frame, text=f"{len(conflicts)}건의 항목을 이 PC와 {other_name}가 동시에 고쳤습니다.\n"
                          "나머지 변경은 이미 자동으로 합쳐졌습니다. 아래 항목만 어느 쪽을 남길지 고르세요.",
              style="Muted.TLabel", justify="left", wraplength=720).pack(anchor="w", pady=(0, 8))

    buttons = ttk.Frame(frame)
    buttons.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))

    holder = ttk.Frame(frame)
    holder.pack(fill=tk.BOTH, expand=True)
    canvas = tk.Canvas(holder, highlightthickness=0, bg=app.theme.color("bg"))
    scroll = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
    body = ttk.Frame(canvas)
    body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
    window_id = canvas.create_window((0, 0), window=body, anchor="nw")
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window_id, width=e.width))
    canvas.configure(yscrollcommand=scroll.set)
    canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scroll.pack(side=tk.RIGHT, fill=tk.Y)
    canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

    vars_ = {}   # 선택 키 → StringVar("mine"|"theirs")
    for conflict in conflicts:
        box = ttk.LabelFrame(body, text=f" {conflict['label']} ", padding=8)
        box.pack(fill=tk.X, padx=(0, 6), pady=(0, 8))
        if conflict["kind"] == merge.KIND_FIELDS:
            header = ttk.Frame(box)
            header.pack(fill=tk.X)
            for col, text in enumerate(("칸", "내 값", f"{other_name} 값", "남길 쪽")):
                ttk.Label(header, text=text, style="Muted.TLabel").grid(row=0, column=col, sticky="w", padx=6)
            for row, field in enumerate(conflict["fields"], start=1):
                var = tk.StringVar(value="theirs")
                vars_[(conflict["uid"], field["key"])] = var
                ttk.Label(header, text=_LABELS.get(field["key"], field["key"])).grid(row=row, column=0, sticky="w", padx=6)
                ttk.Label(header, text=_show(field["mine"])).grid(row=row, column=1, sticky="w", padx=6)
                ttk.Label(header, text=_show(field["theirs"])).grid(row=row, column=2, sticky="w", padx=6)
                pick = ttk.Frame(header)
                pick.grid(row=row, column=3, sticky="w", padx=6)
                ttk.Radiobutton(pick, text="내 값", value="mine", variable=var).pack(side=tk.LEFT)
                ttk.Radiobutton(pick, text=f"{other_name} 값", value="theirs", variable=var).pack(side=tk.LEFT, padx=(8, 0))
            header.columnconfigure(1, weight=1)
            header.columnconfigure(2, weight=1)
        else:
            var = tk.StringVar(value="theirs")
            vars_[conflict["uid"]] = var
            if conflict["kind"] == merge.KIND_MINE_DELETED:
                text = f"내가 지운 카드를 {other_name}가 고쳤습니다."
                mine_text, theirs_text = "지운 채로 두기", f"{other_name}가 고친 카드 살리기"
            else:
                text = f"{other_name}가 지운 카드를 내가 고쳤습니다."
                mine_text, theirs_text = "내가 고친 카드 살리기", "지운 채로 두기"
            ttk.Label(box, text=text).pack(anchor="w")
            row = ttk.Frame(box)
            row.pack(anchor="w", pady=(4, 0))
            ttk.Radiobutton(row, text=mine_text, value="mine", variable=var).pack(side=tk.LEFT)
            ttk.Radiobutton(row, text=theirs_text, value="theirs", variable=var).pack(side=tk.LEFT, padx=(12, 0))

    outcome = {"choices": None}

    def confirm():
        outcome["choices"] = {key: var.get() for key, var in vars_.items()}
        dialog.destroy()

    ttk.Button(buttons, text="이 선택으로 저장", style="Primary.TButton", command=confirm).pack(side=tk.LEFT)
    ttk.Button(buttons, text="나중에", command=dialog.destroy).pack(side=tk.RIGHT)
    dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    dialog.grab_set()
    dialog.focus_set()
    app.root.wait_window(dialog)
    return outcome["choices"]
