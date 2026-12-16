"""跨工具能力组合：把个人数据库 + 邮箱 + ehall + 手机端 + 成长规则串成一条完整流程。

对齐 Lab1 第5项「能力组合」——官方示例流程：
    收到办事通知 → 检索个人资料 → 整理待补材料 → 在手机上向你追问
    → 准备 ehall 表单和邮件草稿 → 你核对后分别提交、发送 → 结果归档到个人数据库

本模块实现一个可运行、可观察、幂等的版本，并在每一步注入成长规则（R001-R003）。
所有破坏性操作（提交/发送）都必须经过用户明确确认，否则拒绝。
"""
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from llm import chat
from personal_db import search, format_sources, build_index, is_stale
from mock_smail import MockSmail
from mock_ehall import MockEhall
from phone_gateway import PhoneGateway
from growth import load_rules, match_rules, format_rules

# 归档写回 data/notes/，这样个人数据库下次检索能命中（形成闭环）
ARCHIVE_PATH = Path(__file__).resolve().parent.parent / "data" / "notes" / "办理归档.md"

PLAN_SYSTEM_PROMPT = """你是个人事务助手。根据【通知】【个人资料】【成长规则】整理办理计划。
规则：
1. 列出需要准备的材料清单和每项事务的关键字段。
2. 严格遵守成长规则（尤其日期区分、高风险操作）。
3. 不要编造资料里没有的事实，缺失信息用【待补充】标注。
4. 中文、简洁、分条列出。

【通知】
{mail}

【个人资料原文】
{context}

【成长规则】
{rules}
"""


@dataclass
class WorkflowResult:
    steps: list[dict] = field(default_factory=list)
    plan: str = ""
    archived: bool = False
    status: str = ""

    def render(self) -> str:
        lines = ["=== 完整流程：会成长的个人助手 ===", ""]
        for i, s in enumerate(self.steps, 1):
            lines.append(f"{i}. {s['name']}：{s['detail']}")
        lines.append("")
        lines.append("--- 办理计划（模型生成）---")
        lines.append(self.plan)
        lines.append("")
        lines.append(f"归档到个人数据库：{'是' if self.archived else '否'}")
        return "\n".join(lines)


def _wait_phone_answer(
    task_id: str,
    request_id: str,
    timeout: int = 300,
    interval: float = 1.0,
) -> str:
    """轮询本次审批，等手机看板上真的点了按钮。

    只认当前 request_id，不会被同一任务上一次的旧答复误触发。
    超时返回"超时"——保守原则：没等到明确确认就不做破坏性操作。
    """
    deadline = time.time() + timeout
    while True:
        gw = PhoneGateway()  # 每次重新读盘，看到手机写入的最新状态
        for req in gw.state.get("pending_confirm", []):
            if req.get("task_id") != task_id or req.get("request_id") != request_id:
                continue
            if req.get("status") == "answered":
                return req.get("answer") or "取消"
            if req.get("status") == "expired":
                return "超时"
        remaining = deadline - time.time()
        if remaining <= 0:
            return "超时"
        time.sleep(min(interval, remaining))


def _ask_on_phone(
    phone: PhoneGateway,
    task_id: str,
    question: str,
    preview: str,
    *,
    wait_phone: bool,
    auto_answer: str,
    wait_timeout: int,
) -> tuple[dict, str]:
    """发起一次独立审批，返回 (审批请求, 用户答复)。

    每次审批都有独立 request_id；手机端可看到 question 与 preview。
    非 --wait-phone 模式（测试/自动运行）用 auto_answer 模拟用户点击。
    """
    req = phone.request_confirm(
        task_id,
        question,
        ["确认", "取消"],
        preview=preview,
        timeout=wait_timeout,
    )
    if wait_phone:
        print(f"\n[等待手机确认] {question}", flush=True)
        answer = _wait_phone_answer(task_id, req["request_id"], timeout=wait_timeout)
        print(f"[收到手机答复] {answer}", flush=True)
    else:
        answer = auto_answer
        phone.answer_confirm(task_id, answer, req["request_id"])
    return req, answer


def _ehall_preview_text(preview: dict) -> str:
    """把 ehall 的待提交字段和后果整理成手机可读的审批预览。"""
    lines = [f"【{preview.get('task', 'ehall 事务')} · 提交前核对】"]
    lines.extend(f"  {key}：{value}" for key, value in preview.get("fields", {}).items())
    if preview.get("consequence"):
        lines.append(f"后果：{preview['consequence']}")
    if preview.get("warning"):
        lines.append(preview["warning"])
    return "\n".join(lines)


def _email_preview_text(notice, subject: str, body: str) -> str:
    """把已保存的最终邮件草稿整理成手机可读的审批预览。"""
    return "\n".join([
        "【待发送邮件 · 发送前核对】",
        f"收件人：{notice.sender}",
        f"主题：{subject}",
        "正文：",
        body,
    ])


def run_workflow(
    *,
    fresh: bool = False,
    user_confirm_submit: bool = True,
    user_confirm_send: bool = True,
    use_llm: bool = True,
    wait_phone: bool = False,
    wait_timeout: int = 300,
    reset_backends: bool = False,
) -> WorkflowResult:
    """执行完整能力组合流程。

    use_llm=False 时跳过模型调用（用于纯状态机测试，不花 Token）。
    正常流程有两道独立审批：① 提交 ehall 表单；② 发送最终邮件。
    wait_phone=False 时用 user_confirm_submit / user_confirm_send 模拟用户答复。
    wait_phone=True 时不替用户作答，而是把两次请求依次挂到手机看板上，
    每次阻塞等待手机上真的点了"确认/取消"（每次最多 wait_timeout 秒）。
    reset_backends=True 时重置模拟邮箱和 ehall 的状态（演示前用，避免
    上一轮已发送/已提交导致幂等状态机拒绝），但不动手机看板的任务。
    """
    result = WorkflowResult()

    # 初始化各模块（共享同一批模拟数据）
    if is_stale():
        build_index()
    mail = MockSmail(fresh=fresh or reset_backends)
    eh = MockEhall(fresh=fresh or reset_backends)
    phone = PhoneGateway(fresh=fresh)

    # 步骤 1：任务来源（手机端联动）
    # 优先接管手机上已发起、还在 submitted 状态的任务；没有才由流程自己新建一条。
    # 这样"手机点发起 → 电脑跑流程"是同一条任务，演示时不会出现两条重复记录。
    adopted = [t for t in phone.view_tasks() if t.get("status") == "submitted"]
    if adopted:
        task = adopted[-1]
        detail = f"接管手机任务 {task['id']} {task['title']}"
    else:
        task = phone.submit_task("办理奖学金申请", "收到教务处通知，需补材料并回邮件")
        detail = f"{task['id']} {task['title']}"
    phone.update_status(task["id"], "processing")
    result.steps.append({"name": "手机发起任务", "detail": detail})

    # 步骤 2：收到办事通知（邮箱）——取第一条奖学金通知及其历史
    notice = mail.get_message("m001")
    thread = mail.get_thread("m001")
    result.steps.append({"name": "邮箱收到通知", "detail": f"{notice.subject}，线程 {len(thread)} 封"})

    # 步骤 3：检索个人资料 + 加载成长规则（共享上下文）
    hits = search(f"{notice.subject} {notice.body}", top_k=4, auto_index=False)
    context = format_sources(hits) if hits else "（无相关资料）"
    rules = match_rules(f"{notice.subject} {notice.body}")
    rules_text = format_rules(rules)
    result.steps.append({
        "name": "检索资料+成长规则",
        "detail": f"命中 {len(hits)} 处资料、{len(rules)} 条成长规则",
    })

    # 步骤 4：模型整理办理计划（能力组合的核心：跨工具共享上下文）
    if use_llm:
        resp = chat([{"role": "system", "content": PLAN_SYSTEM_PROMPT.format(
            mail=f"{notice.subject}\n{notice.body}",
            context=context,
            rules=rules_text or "（无）",
        )}, {"role": "user", "content": "整理办理计划。"}])
        result.plan = resp.content.strip() if resp.ok else f"【生成失败】{resp.error}"
    else:
        result.plan = "（测试模式：跳过模型）成绩单 + 导师推荐信最新版；注意截止 01-20 与说明会 01-10 分开。"
    result.steps.append({"name": "生成办理计划", "detail": "跨工具共享上下文，模型整理"})

    # 步骤 5：第一次独立审批——只针对 ehall 提交，先展示字段和后果
    fields = {
        "学号": "2021000188", "姓名": "李明", "成绩单": "已上传",
        "导师推荐信": "最新版模板", "申请类型": "校级一等奖学金",
    }
    preview = eh.fill_form("scholarship", fields)
    form_ok = bool(preview.get("ok"))
    answer1 = "未发起"
    if form_ok:
        _, answer1 = _ask_on_phone(
            phone,
            task["id"],
            "是否确认提交 ehall 奖学金申请？",
            _ehall_preview_text(preview),
            wait_phone=wait_phone,
            auto_answer="确认" if user_confirm_submit else "取消",
            wait_timeout=wait_timeout,
        )
        result.steps.append({"name": "手机确认①：ehall 提交", "detail": f"用户答复：{answer1}"})
    else:
        result.steps.append({
            "name": "手机确认①：ehall 提交",
            "detail": f"未发起：表单预览失败（{preview.get('reason', 'unknown')}）",
        })

    # 步骤 6：只有用户在手机明确确认第一次审批后，才提交 ehall
    submitted = False
    if form_ok and answer1 == "确认":
        submit = eh.confirm_submit("scholarship", user_confirmed=True)
        submitted = bool(submit.get("ok"))
        submit_detail = "已提交" if submitted else f"提交失败（{submit.get('reason', 'unknown')}）"
    elif not form_ok:
        submit_detail = "表单预览失败，未提交"
    else:
        submit_detail = "用户未确认，已拒绝提交"
    result.steps.append({
        "name": "ehall 表单",
        "detail": f"提交前展示 {len(fields)} 个字段及后果；{submit_detail}",
    })

    # 步骤 7：第二次独立审批——此时才保存并展示最终邮件草稿，确认后才发送
    sent = False
    send_detail = "已拒绝提交，未发送"
    if submitted:
        subject = f"Re: {notice.subject}"
        mail.save_draft("m001", subject, result.plan)
        _, answer2 = _ask_on_phone(
            phone,
            task["id"],
            "是否确认发送这封回复邮件？",
            _email_preview_text(notice, subject, result.plan),
            wait_phone=wait_phone,
            auto_answer="确认" if user_confirm_send else "取消",
            wait_timeout=wait_timeout,
        )
        if answer2 == "确认":
            send = mail.approve_send("m001")
            sent = bool(send.get("ok"))
            send_detail = "已发送" if sent else f"发送失败（{send.get('reason', 'unknown')}）"
        else:
            send_detail = "草稿保留未发送"
        result.steps.append({
            "name": "邮件草稿 + 手机确认②：发送",
            "detail": f"用户答复：{answer2}；{send_detail}",
        })
    else:
        result.steps.append({
            "name": "邮件草稿 + 手机确认②：发送",
            "detail": send_detail,
        })

    # 步骤 8：结果归档回个人数据库（闭环）
    if submitted and sent:
        archive_text = (
            f"\n## {notice.date} 奖学金申请办理归档\n"
            f"- 事务：ehall 奖学金申请（已提交）\n"
            f"- 邮件：已回复教务处通知\n"
            f"- 手机确认：提交表单、发送邮件两次独立确认\n"
            f"- 依据成长规则：{'、'.join(r.rid for r in rules) or '无'}\n"
        )
        with ARCHIVE_PATH.open("a", encoding="utf-8") as f:
            f.write(archive_text)
        result.archived = True
        archive_detail = "办理结果已写入 data/notes/办理归档.md（可被下次检索命中）"
    else:
        archive_detail = "有操作未确认，未归档"
    result.steps.append({"name": "结果归档", "detail": archive_detail})

    # 任务状态与手机看板的状态文案对齐，方便直接看板确认结果
    if result.archived:
        final_status = "done"
    elif answer1 == "超时":
        final_status = "expired"
    elif not submitted:
        final_status = "cancelled" if form_ok and answer1 == "取消" else "failed"
    else:
        final_status = "partial"  # 表单已提交，但邮件未发送
    result.status = final_status
    phone.update_status(task["id"], final_status)
    return result


if __name__ == "__main__":
    import sys
    fresh = "--fresh" in sys.argv
    no_submit = "--no-confirm-submit" in sys.argv
    no_send = "--no-confirm-send" in sys.argv
    wait_phone = "--wait-phone" in sys.argv
    no_llm = "--no-llm" in sys.argv
    reset_backends = "--reset-backends" in sys.argv
    r = run_workflow(
        fresh=fresh,
        user_confirm_submit=not no_submit,
        user_confirm_send=not no_send,
        use_llm=not no_llm,
        wait_phone=wait_phone,
        reset_backends=reset_backends,
    )
    print(r.render())
