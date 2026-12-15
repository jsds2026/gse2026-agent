"""成长机制：把成功流程和用户的纠正沉淀成可读可改的规则，新会话自动加载并应用。

对齐 Lab1 官方要求：
    「将成功流程和你的纠正保存成可阅读、可修改的脚本、技能或记忆，用 Git 管理。
      例如，你指出"不要把报名截止时间当成活动开始时间"，助手应当能在新会话中
      将这条规则用于另一份通知。」

设计：
- 规则唯一数据源 = data/rules/LESSONS.md，纯 Markdown，记事本可直接读改（进 Git）。
- 每条规则是一个 ## 小节，含 场景/规则/来源/命中词 四个字段。
- load_rules() 全量读取；match_rules(text) 按命中词挑出与当前任务相关的规则。
- format_rules() 把规则渲染成 system prompt 片段，供各助手注入。
- learn_rule() 追加新规则（自动编号）；这是"纠正一次、以后都记住"的入口。
"""
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = PROJECT_ROOT / "data" / "rules"
RULES_PATH = RULES_DIR / "LESSONS.md"

HEADER = """# Agent 成长规则

本文件记录用户的纠正和成功流程，是可读可改的记忆（纯 Markdown）。
Agent 每次启动会加载这里的所有规则，并按「命中词」匹配到当前任务后注入提示词。
要新增规则，可手动按下面格式加 `##` 小节，或用 `python src/growth.py --learn`。

"""


@dataclass
class Rule:
    rid: str
    scene: str
    rule: str
    source: str
    keywords: list[str]
    success: bool = False  # True 表示是成功流程，False 表示用户的纠正

    def matches(self, text: str) -> bool:
        low = text.lower()
        return any(k.lower() in low for k in self.keywords)


def _ensure_file():
    RULES_DIR.mkdir(parents=True, exist_ok=True)
    if not RULES_PATH.exists():
        RULES_PATH.write_text(HEADER, encoding="utf-8")


def load_rules() -> list[Rule]:
    """从 Markdown 解析所有规则。解析失败的小节跳过，不影响其他规则。"""
    _ensure_file()
    text = RULES_PATH.read_text(encoding="utf-8")
    rules = []
    for block in re.split(r"\n(?=## )", text):
        m = re.search(r"^##\s+(R\d+)\s*·\s*(.+)$", block, re.M)
        if not m:
            continue
        rid, title = m.group(1), m.group(2).strip()

        def field(name: str) -> str:
            fm = re.search(rf"^-\s*{name}：\s*(.+)$", block, re.M)
            return fm.group(1).strip() if fm else ""

        kw_text = field("命中词")
        keywords = [k.strip() for k in re.split(r"[,，、]", kw_text) if k.strip()]
        rules.append(Rule(
            rid=rid,
            scene=field("场景") or title,
            rule=field("规则"),
            source=field("来源"),
            keywords=keywords,
            success="成功流程" in field("来源") or title.startswith("成功"),
        ))
    return rules


def match_rules(text: str) -> list[Rule]:
    """按命中词挑出与当前任务相关的规则。"""
    return [r for r in load_rules() if r.matches(text)]


def format_rules(rules: list[Rule]) -> str:
    """渲染成 system prompt 片段。"""
    if not rules:
        return ""
    lines = ["【必须遵守的成长规则（来自用户纠正和成功经验）】"]
    for r in rules:
        lines.append(f"- ({r.rid} / 场景：{r.scene}) {r.rule}")
    return "\n".join(lines)


def learn_rule(scene: str, rule: str, keywords: list[str], *, success: bool = False) -> Rule:
    """追加一条规则（纠正或成功流程），自动编号。这是"记住这次纠正"的入口。"""
    _ensure_file()
    rules = load_rules()
    nums = [int(re.search(r"\d+", r.rid).group()) for r in rules if re.search(r"\d+", r.rid)]
    next_num = max(nums, default=0) + 1
    rid = f"R{next_num:03d}"
    source = ("成功流程沉淀" if success else "用户纠正") + f"（{datetime.now():%Y-%m-%d}）"

    block = (
        f"\n## {rid} · {scene}\n"
        f"- 场景：{scene}\n"
        f"- 规则：{rule}\n"
        f"- 来源：{source}\n"
        f"- 命中词：{', '.join(keywords)}\n"
    )
    with RULES_PATH.open("a", encoding="utf-8") as f:
        f.write(block)
    return Rule(rid, scene, rule, source, keywords, success)


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    if args and args[0] == "--learn":
        # 用法：python src/growth.py --learn "场景" "规则" "词1,词2"
        if len(args) < 4:
            print("用法：python src/growth.py --learn <场景> <规则> <命中词,逗号分隔>")
            sys.exit(1)
        r = learn_rule(args[1], args[2], [k for k in args[3].split(",") if k])
        print(f"已记住新规则 {r.rid}：{r.rule}")
    else:
        rules = load_rules()
        print(f"已加载 {len(rules)} 条成长规则：\n")
        for r in rules:
            print(f"  {r.rid} [{r.scene}] {r.rule}")
            print(f"      命中词：{', '.join(r.keywords)}")
