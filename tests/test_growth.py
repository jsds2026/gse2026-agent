"""成长机制测试：规则持久化、按场景匹配、跨会话复用（不花 Token）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from growth import Rule, load_rules, match_rules, format_rules, learn_rule, RULES_PATH

passed = 0
failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}")


# 备份规则文件，测试结束恢复，保证可重复运行
ORIGINAL = RULES_PATH.read_text(encoding="utf-8")

print("=== 测试 1：规则从 Markdown 正确解析 ===")
rules = load_rules()
check("已加载 3 条规则", len(rules) == 3)
check("规则有命中词", all(r.keywords for r in rules))
check("规则内容可读", any("截止时间" in r.rule for r in rules))

print("\n=== 测试 2：按场景匹配（相关性）===")
date_rules = match_rules("关于报名截止时间和活动开始时间的通知")
check("日期通知命中日期规则", any("截止" in r.rule for r in date_rules))
drop_rules = match_rules("我想办理退课")
check("退课请求命中高风险规则", any("退课" in r.rule for r in drop_rules))
check("退课请求不命中日期规则", not any("截止" in r.rule for r in drop_rules))

print("\n=== 测试 3：格式化进 system prompt ===")
prompt_frag = format_rules(date_rules)
check("提示词片段含成长规则标题", "成长规则" in prompt_frag)
check("提示词片段含具体规则", "分别确认" in prompt_frag)

print("\n=== 测试 4：跨会话复用（核心：记住一次，以后都用）===")
# 模拟"新会话"：重新加载（等价于程序重启后再 load）
new_session_rules = load_rules()
new_match = match_rules("另一份完全不同的通知，注意报名截止")
check("新会话仍能加载到规则", len(new_session_rules) == 3)
check("新会话对新通知仍能应用日期规则", any("截止" in r.rule for r in new_match))

print("\n=== 测试 5：新增纠正会被持久化 ===")
before = len(load_rules())
learn_rule("邮件署名", "所有对外邮件落款用姓名李明", "邮件,落款,署名", success=False)
after = load_rules()
check("规则数 +1", len(after) == before + 1)
check("新规则能被重新加载", any("落款用姓名李明" in r.rule for r in after))

# 恢复规则文件
RULES_PATH.write_text(ORIGINAL, encoding="utf-8")

print(f"\n结果：{passed} 通过，{failed} 失败")
sys.exit(1 if failed else 0)
