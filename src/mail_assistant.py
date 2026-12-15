"""邮件助手：收新邮件 -> 关联历史 -> 查个人资料 -> 拟草稿 -> 用户确认 -> 发送。

对齐 Lab1 第2项「持续关联 smail 邮箱」：
- 持续获取新邮件（MockSmail.fetch_new，幂等）
- 关联历史往来（get_thread）
- 结合个人资料拟草稿（personal_db.search + llm.chat）
- 发送用户确认的最终版本（approve_send 前绝不发送）
- 重复检查不重复处理/发送（processed_ids + sent_ids）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from llm import chat
from personal_db import search, format_sources, build_index, is_stale
from mock_smail import MockSmail

DRAFT_SYSTEM_PROMPT = """你是个人邮件助理。根据【邮件内容】【历史往来】【个人资料原文】拟一封回复草稿。
规则：
1. 只使用提供的信息，不编造原文里没有的事实（尤其日期、姓名、学号）。
2. 注意区分不同日期（如"说明会时间"与"提交截止时间"不要混淆）。
3. 语气礼貌、简洁、中文。
4. 如果信息不足，草稿里用【待补充：...】标出，不要自己填。
5. 只输出草稿正文，不要解释、不要加"以下是草稿"之类的话。

【邮件内容】
{mail}

【历史往来】
{thread}

【个人资料原文】
{context}
"""


def prepare_drafts(box: MockSmail, *, top_k: int = 4) -> list[dict]:
    """为所有未处理的新邮件拟草稿。幂等：已处理的邮件直接跳过。"""
    if is_stale():
        build_index()

    new_mails = box.fetch_new()          # 未处理的才返回
    prepared = []

    for mail in new_mails:
        # 1. 关联历史往来（同一 thread 的其他邮件）
        thread = box.get_thread(mail.id)
        thread_text = "\n---\n".join(
            f"{m.date} {m.subject}:\n{m.body}" for m in thread
        )

        # 2. 检索个人资料
        query = f"{mail.subject} {mail.body}"
        hits = search(query, top_k=top_k, auto_index=False)
        context = format_sources(hits) if hits else "（未检索到相关个人资料）"

        # 3. 调模型拟草稿
        result = chat([
            {"role": "system", "content": DRAFT_SYSTEM_PROMPT.format(
                mail=f"{mail.subject}\n{mail.body}",
                thread=thread_text,
                context=context,
            )},
            {"role": "user", "content": "请拟好回复草稿。"},
        ])

        if result.ok:
            subject = f"Re: {mail.subject}" if not mail.subject.startswith("Re:") else mail.subject
            box.save_draft(mail.id, subject, result.content.strip())
        else:
            # 调用失败也标记处理，避免反复重试烧 token；草稿明确写出失败原因
            box.save_draft(mail.id, f"Re: {mail.subject}", f"【草稿生成失败，需人工处理】{result.error}")

        # 4. 标记已处理（幂等核心：之后重复检查不会再处理这封）
        box.mark_processed(mail.id)
        prepared.append({
            "msg_id": mail.id,
            "subject": mail.subject,
            "thread_size": len(thread),
            "sources": [f"{c['file']}:{c['start_line']}-{c['end_line']}" for c in hits],
        })

    return prepared


def show_drafts(box: MockSmail) -> str:
    """把待确认草稿渲染成可读文本，供用户核对。"""
    lines = []
    for d in box.list_drafts(only_pending=True):
        lines.append(f"[{d['msg_id']}] {d['subject']}")
        lines.append("-" * 40)
        lines.append(d["body"])
        lines.append("")
    return "\n".join(lines) or "（没有待确认的草稿）"


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--fresh" in args:
        box = MockSmail(fresh=True)
        print("邮箱已重置。\n")
    else:
        box = MockSmail()

    print("=== 步骤 1：检查新邮件并拟草稿 ===")
    prepared = prepare_drafts(box)
    for p in prepared:
        print(f"  已处理 {p['msg_id']}（{p['subject']}），线程 {p['thread_size']} 封，引用资料 {len(p['sources'])} 处")

    print("\n=== 步骤 2：待确认草稿 ===")
    print(show_drafts(box))

    print("=== 步骤 3：幂等性验证（再次检查不应有新邮件）===")
    print("  再次 fetch_new 结果：", [m.id for m in box.fetch_new()] or "无（正确）")

    print("\n邮箱状态：", box.stats())
    print("\n提示：确认发送请用命令：python src/mail_assistant.py --send <msg_id>")
    print("      （不加 --send 时只会拟草稿，绝不自动发送）")

    if "--send" in args:
        idx = args.index("--send")
        if idx + 1 < len(args):
            target = args[idx + 1]
            print(f"\n=== 用户确认发送 {target} ===")
            print(box.approve_send(target))
