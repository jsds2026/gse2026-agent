"""Lab2 Workspace：把「求解状态」持久化，可中断恢复。

对齐 Lab2 官方要求：
    维护一个持续更新的 Workspace，保存资料来源、当前答案、review 意见和历史较优版本。

本模块只管状态，不调模型——这样上下文工程、主循环、评估都能复用同一份结构。

目录约定：
    data/research/<task_id>/workspace.json —— 单个任务的完整求解状态（运行产物，已 gitignore）
"""
import json
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESEARCH_DIR = PROJECT_ROOT / "data" / "research"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def slugify(text: str, max_len: int = 40) -> str:
    """把问题压成安全的目录名。中文保留，只去掉文件系统敏感字符。"""
    s = re.sub(r"[\\/:*?\"<>|\s]+", "-", text.strip())
    s = re.sub(r"-+", "-", s).strip("-")
    return (s[:max_len] or "task").lower()


@dataclass
class Source:
    """进入上下文的一块资料。"""
    file: str
    heading: str
    start_line: int
    end_line: int
    text: str
    score: float = 0.0
    reason: str = ""          # 为什么被选中

    def cite(self) -> str:
        return f"{self.file} 第{self.start_line}-{self.end_line}行（{self.heading}）"


@dataclass
class Dropped:
    """没进上下文的资料，保留原因以便解释"忽略了什么"。"""
    cite: str
    score: float
    reason: str


@dataclass
class Version:
    """一次求解产出的一版答案，附它的 review 结果。"""
    vid: int
    round_no: int
    guide: str                # 这一轮用的引导 prompt；空串表示直接求解
    parent: int               # 父版本 vid，-1 表示根
    answer: str
    review: dict = field(default_factory=dict)   # {score, issues, open_questions, verdict}
    score: float = 0.0
    tokens: int = 0
    elapsed_ms: int = 0
    kept: bool = False        # 是否被采纳为当前最佳
    note: str = ""
    created_at: str = field(default_factory=_now)


class Workspace:
    """一个任务的完整求解状态。所有写操作立即落盘，进程被杀也能 resume。"""

    def __init__(self, problem: str, *, effort: str = "low", task_id: str = "",
                 budget_rounds: int = 0, budget_tokens: int = 0):
        self.problem = problem
        self.effort = effort
        self.task_id = task_id or f"{slugify(problem)}-{datetime.now().strftime('%H%M%S')}"
        self.budget_rounds = budget_rounds
        self.budget_tokens = budget_tokens

        self.sources: list[Source] = []
        self.dropped: list[Dropped] = []
        self.versions: list[Version] = []
        self.best_vid: int = -1
        self.open_questions: list[str] = []
        self.used_guides: list[str] = []

        self.tokens_used: int = 0
        self.elapsed_ms: int = 0
        self.rounds_done: int = 0
        self.status: str = "created"        # created / running / done / stopped
        self.stop_reason: str = ""
        self.created_at: str = _now()
        self.updated_at: str = _now()

    # ---------- 路径 ----------

    @property
    def dir(self) -> Path:
        return RESEARCH_DIR / self.task_id

    @property
    def path(self) -> Path:
        return self.dir / "workspace.json"

    # ---------- 读写 ----------

    def save(self):
        self.updated_at = _now()
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {
            "problem": self.problem,
            "effort": self.effort,
            "task_id": self.task_id,
            "budget_rounds": self.budget_rounds,
            "budget_tokens": self.budget_tokens,
            "sources": [asdict(s) for s in self.sources],
            "dropped": [asdict(d) for d in self.dropped],
            "versions": [asdict(v) for v in self.versions],
            "best_vid": self.best_vid,
            "open_questions": self.open_questions,
            "used_guides": self.used_guides,
            "tokens_used": self.tokens_used,
            "elapsed_ms": self.elapsed_ms,
            "rounds_done": self.rounds_done,
            "status": self.status,
            "stop_reason": self.stop_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, task_id: str) -> "Workspace":
        path = RESEARCH_DIR / task_id / "workspace.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        ws = cls(data["problem"], effort=data.get("effort", "low"), task_id=data["task_id"],
                 budget_rounds=data.get("budget_rounds", 0), budget_tokens=data.get("budget_tokens", 0))
        ws.sources = [Source(**s) for s in data.get("sources", [])]
        ws.dropped = [Dropped(**d) for d in data.get("dropped", [])]
        ws.versions = [Version(**v) for v in data.get("versions", [])]
        ws.best_vid = data.get("best_vid", -1)
        ws.open_questions = data.get("open_questions", [])
        ws.used_guides = data.get("used_guides", [])
        ws.tokens_used = data.get("tokens_used", 0)
        ws.elapsed_ms = data.get("elapsed_ms", 0)
        ws.rounds_done = data.get("rounds_done", 0)
        ws.status = data.get("status", "created")
        ws.stop_reason = data.get("stop_reason", "")
        ws.created_at = data.get("created_at", _now())
        ws.updated_at = data.get("updated_at", _now())
        return ws

    @classmethod
    def load_or_create(cls, problem: str, *, effort: str, task_id: str = "",
                       budget_rounds: int = 0, budget_tokens: int = 0) -> "Workspace":
        """有同 task_id 的落盘状态就接着跑，否则新建。"""
        if task_id and (RESEARCH_DIR / task_id / "workspace.json").exists():
            return cls.load(task_id)
        return cls(problem, effort=effort, task_id=task_id,
                   budget_rounds=budget_rounds, budget_tokens=budget_tokens)

    # ---------- 状态操作 ----------

    def set_context(self, sources: list[Source], dropped: list[Dropped]):
        self.sources = sources
        self.dropped = dropped
        self.save()

    def add_version(self, *, guide: str, parent: int, answer: str, review: dict,
                    tokens: int, elapsed_ms: int, note: str = "") -> Version:
        v = Version(
            vid=len(self.versions),
            round_no=self.rounds_done,
            guide=guide,
            parent=parent,
            answer=answer,
            review=review,
            score=float(review.get("score", 0.0) or 0.0),
            tokens=tokens,
            elapsed_ms=elapsed_ms,
            note=note,
        )
        self.versions.append(v)
        self.tokens_used += tokens
        self.elapsed_ms += elapsed_ms
        if guide and guide not in self.used_guides:
            self.used_guides.append(guide)
        self.save()
        return v

    def best(self) -> Version | None:
        if self.best_vid < 0:
            return None
        for v in self.versions:
            if v.vid == self.best_vid:
                return v
        return None

    def adopt(self, vid: int):
        """把某一版设为当前最佳。旧的最佳不删——历史较优版本要留着。"""
        for v in self.versions:
            v.kept = (v.vid == vid)
        self.best_vid = vid
        self.save()

    def set_open_questions(self, questions: list[str]):
        self.open_questions = questions[:8]
        self.save()

    def finish(self, status: str, reason: str):
        self.status = status
        self.stop_reason = reason
        self.save()

    # ---------- 预算 ----------

    def budget_exhausted(self) -> tuple[bool, str]:
        if self.budget_rounds and self.rounds_done >= self.budget_rounds:
            return True, f"轮数预算用完（{self.rounds_done}/{self.budget_rounds}）"
        if self.budget_tokens and self.tokens_used >= self.budget_tokens:
            return True, f"token 预算用完（{self.tokens_used}/{self.budget_tokens}）"
        return False, ""

    # ---------- 搜索树 ----------

    def tree(self) -> list[dict]:
        """把版本列表还原成搜索树：节点是求解状态，边是一次引导。"""
        nodes = []
        for v in self.versions:
            nodes.append({
                "vid": v.vid,
                "parent": v.parent,
                "round": v.round_no,
                "guide": v.guide or "（直接求解）",
                "score": v.score,
                "kept": v.kept,
                "children": [x.vid for x in self.versions if x.parent == v.vid],
            })
        return nodes

    # ---------- 报告 ----------

    def context_report(self) -> str:
        lines = [f"上下文：选入 {len(self.sources)} 块，丢弃 {len(self.dropped)} 块"]
        for s in self.sources:
            lines.append(f"  ✓ [{s.score}] {s.cite()} —— {s.reason}")
        for d in self.dropped:
            lines.append(f"  ✗ [{d.score}] {d.cite} —— {d.reason}")
        return "\n".join(lines)

    def version_report(self) -> str:
        lines = [f"共 {len(self.versions)} 版，token {self.tokens_used}，耗时 {self.elapsed_ms/1000:.1f}s"]
        for v in self.versions:
            mark = "★最佳" if v.vid == self.best_vid else "     "
            guide = v.guide or "（直接求解）"
            lines.append(f"  {mark} v{v.vid} 轮{v.round_no} 分{v.score} · {guide[:28]}")
        return "\n".join(lines)

    def render(self) -> str:
        best = self.best()
        out = [
            "=" * 60,
            f"Lab2 Deep Research · effort={self.effort} · {self.status}",
            f"任务：{self.problem}",
            "=" * 60,
            "",
            self.context_report(),
            "",
            self.version_report(),
            "",
            f"停止原因：{self.stop_reason or '（未结束）'}",
            "",
            "--- 最佳答案 ---",
            best.answer if best else "（无）",
        ]
        if best and best.review.get("issues"):
            out += ["", "--- 最佳答案仍存在的问题 ---"]
            out += [f"  - {i}" for i in best.review["issues"]]
        if self.open_questions:
            out += ["", "--- 未解决的问题 ---"]
            out += [f"  - {q}" for q in self.open_questions]
        return "\n".join(out)


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        if not RESEARCH_DIR.exists():
            print("还没有任何任务")
        else:
            for d in sorted(RESEARCH_DIR.iterdir()):
                f = d / "workspace.json"
                if not f.exists():
                    continue
                data = json.loads(f.read_text(encoding="utf-8"))
                best = data.get("best_vid", -1)
                score = data["versions"][best]["score"] if best >= 0 and data.get("versions") else "-"
                print(f"{data['task_id']}  effort={data['effort']}  {data['status']}  "
                      f"版本{len(data.get('versions', []))}  最佳分{score}")
    elif len(sys.argv) >= 2 and sys.argv[1] == "show":
        print(Workspace.load(sys.argv[2]).render())
    else:
        print("用法：python src/research_workspace.py list | show <task_id>")
