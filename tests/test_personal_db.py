"""个人数据库测试：检索命中、出处定位、增量更新。不依赖模型 API。"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import personal_db as db


def test_tokenize_chinese():
    toks = db.tokenize("学号是多少")
    assert "学" in toks and "号" in toks and "学号" in toks, toks
    print("PASS 中文分词（单字+bigram）")


def test_chunk_records_lines():
    text = "# 标题\n\n第一行内容\n第二行内容\n\n## 小节\n\n另一段\n"
    chunks = db.chunk_markdown(text, "test.md")
    assert len(chunks) >= 2, chunks
    assert all(c.start_line >= 1 and c.end_line >= c.start_line for c in chunks)
    assert any(c.heading == "小节" for c in chunks)
    print("PASS 切块记录行号与标题")


def test_search_hit_and_source():
    db.build_index()
    rs = db.search("学号", top_k=3)
    assert rs, "检索无结果"
    top = rs[0]
    assert top["file"].endswith(".md"), top
    assert "学号" in top["text"], top
    assert top["start_line"] > 0
    print(f"PASS 检索命中并带出处：{top['file']} 第{top['start_line']}-{top['end_line']}行")


def test_incremental_update():
    """改一个文件 -> is_stale 变 True -> 重建只更新该文件。"""
    db.build_index()
    assert not db.is_stale(), "刚建完索引不应为 stale"

    target = db.NOTES_DIR / "个人档案.md"
    original = target.read_text(encoding="utf-8")
    try:
        with target.open("a", encoding="utf-8") as f:
            f.write("\n\n## 增量测试段落\n- 这是一条用于验证索引更新的测试记录。\n")
        assert db.is_stale(), "修改文件后应检测到 stale"
        stat = db.build_index()
        assert stat["updated"] >= 1, stat
        assert not db.is_stale(), "重建后应恢复最新"
        rs = db.search("增量测试段落", top_k=2)
        assert rs and "增量测试段落" in rs[0]["text"], rs
        print("PASS 增量更新：改文件->检测到->只更新->检索到新内容")
    finally:
        target.write_text(original, encoding="utf-8")
        db.build_index()


def test_format_sources():
    hits = db.search("邮箱", top_k=1)
    ctx = db.format_sources(hits)
    assert "文件：" in ctx and "行" in ctx, ctx
    print("PASS 出处上下文格式化")


if __name__ == "__main__":
    test_tokenize_chinese()
    test_chunk_records_lines()
    test_search_hit_and_source()
    test_incremental_update()
    test_format_sources()
    print("\n全部测试通过。")
