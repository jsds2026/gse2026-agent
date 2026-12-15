"""个人数据库：Markdown 资料的索引、检索与增量更新。

设计目标（对齐 Lab1「个人数据库」能力）：
1. 索引个人资料，回答时能定位到原文（文件名 + 行号）。
2. 资料变化时增量更新索引（靠文件 hash 检测，没变就跳过）。
3. 零额外依赖：中文用字符 bigram + TF-IDF 自己实现，方便阅读和改造。

目录约定：
    data/notes/    —— 存放个人资料 Markdown（可直接阅读、修改）
    data/index.json —— 生成的索引（可随时重建，属运行产物）
"""
import hashlib
import json
import math
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
NOTES_DIR = PROJECT_ROOT / "data" / "notes"
INDEX_PATH = PROJECT_ROOT / "data" / "index.json"
INDEX_VERSION = 1


# ---------- 数据结构 ----------

@dataclass
class Chunk:
    file: str          # 相对 data/notes 的路径
    heading: str       # 所属标题
    start_line: int    # 起始行号（1-based）
    end_line: int      # 结束行号
    text: str          # 正文


@dataclass
class FileMeta:
    hash: str
    size: int
    mtime: float


# ---------- 文本处理 ----------

def tokenize(text: str) -> list[str]:
    """中文按字符 bigram，英文/数字按单词。零依赖，对中文检索够用。"""
    text = text.lower()
    tokens = []
    # 英文单词和数字
    for m in re.findall(r"[a-z0-9]+", text):
        tokens.append(m)
    # 中文连续串 -> 单字 + 相邻 bigram（单字保证短查询也能命中）
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        for ch in run:
            tokens.append(ch)
        for i in range(len(run) - 1):
            tokens.append(run[i:i + 2])
    return tokens


def chunk_markdown(text: str, file: str, max_chars: int = 500) -> list[Chunk]:
    """按标题分节、按空行分段切块，记录每个块的标题和行号。"""
    lines = text.splitlines()
    chunks = []
    heading = "(开头)"
    buf: list[str] = []
    start = 1

    def flush(end_line: int):
        nonlocal buf, start
        body = "\n".join(buf).strip()
        if body:
            chunks.append(Chunk(file, heading, start, end_line, body))
        buf = []

    for idx, line in enumerate(lines, start=1):
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            flush(idx - 1)
            heading = m.group(2).strip()
            start = idx
            buf = [line]
        elif line.strip() == "":
            flush(idx)
            start = idx + 1
        else:
            if not buf:
                start = idx
            buf.append(line)
            if sum(len(x) for x in buf) >= max_chars:
                flush(idx)
                start = idx + 1
    flush(len(lines))
    return chunks


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


# ---------- 索引构建（增量） ----------

def _iter_notes() -> list[Path]:
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(NOTES_DIR.rglob("*.md"))


def build_index(force: bool = False) -> dict:
    """扫描 notes 目录，增量重建索引。hash 未变的文件跳过切块。"""
    old = {}
    if INDEX_PATH.exists() and not force:
        try:
            old = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except Exception:
            old = {}

    old_files = old.get("files", {})
    old_chunks = old.get("chunks", [])

    new_files: dict[str, dict] = {}
    new_chunks: list[dict] = []
    added = updated = unchanged = 0

    for path in _iter_notes():
        rel = path.relative_to(NOTES_DIR).as_posix()
        digest = file_hash(path)
        stat = path.stat()
        meta = FileMeta(digest, stat.st_size, stat.st_mtime)

        if rel in old_files and old_files[rel]["hash"] == digest:
            # 未变化：复用旧块
            new_files[rel] = asdict(meta)
            new_chunks += [c for c in old_chunks if c["file"] == rel]
            unchanged += 1
            continue

        text = path.read_text(encoding="utf-8", errors="replace")
        chunks = chunk_markdown(text, rel)
        new_chunks += [asdict(c) for c in chunks]
        new_files[rel] = asdict(meta)
        if rel in old_files:
            updated += 1
        else:
            added += 1

    # 删掉已移除文件的旧块
    new_chunks = [c for c in new_chunks if c["file"] in new_files]

    index = {
        "version": INDEX_VERSION,
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "files": new_files,
        "chunks": new_chunks,
    }
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"added": added, "updated": updated, "unchanged": unchanged, "total_chunks": len(new_chunks)}


def load_index() -> dict:
    if not INDEX_PATH.exists():
        return {"version": INDEX_VERSION, "files": {}, "chunks": []}
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def is_stale() -> bool:
    """检测资料是否比索引新（有新增/修改/删除）。"""
    index = load_index()
    current = {p.relative_to(NOTES_DIR).as_posix(): file_hash(p) for p in _iter_notes()}
    indexed = {f: m["hash"] for f, m in index.get("files", {}).items()}
    return current != indexed


# ---------- 检索（TF-IDF） ----------

def _build_tf(chunk_text: str) -> dict[str, int]:
    tf: dict[str, int] = {}
    for t in tokenize(chunk_text):
        tf[t] = tf.get(t, 0) + 1
    return tf


def search(query: str, top_k: int = 5, auto_index: bool = True) -> list[dict]:
    """检索与查询最相关的块。auto_index=True 时若发现资料变动会先增量更新索引。"""
    if auto_index and is_stale():
        build_index()

    index = load_index()
    chunks = index.get("chunks", [])
    if not chunks:
        return []

    tfs = [_build_tf(c["text"]) for c in chunks]
    n = len(chunks)
    df: dict[str, int] = {}
    for tf in tfs:
        for t in tf:
            df[t] = df.get(t, 0) + 1

    q_tokens = tokenize(query)
    if not q_tokens:
        return []
    q_tf: dict[str, int] = {}
    for t in q_tokens:
        q_tf[t] = q_tf.get(t, 0) + 1

    scored = []
    for i, tf in enumerate(tfs):
        score = 0.0
        for t, qcount in q_tf.items():
            if t not in tf:
                continue
            idf = math.log((n + 1) / (df.get(t, 0) + 1)) + 1
            tf_val = 1 + math.log(tf[t])
            q_val = 1 + math.log(qcount)
            score += tf_val * idf * q_val
        if score > 0:
            scored.append((score, i))

    scored.sort(reverse=True)
    results = []
    for score, i in scored[:top_k]:
        c = dict(chunks[i])
        c["score"] = round(score, 4)
        results.append(c)
    return results


def format_sources(chunks: list[dict]) -> str:
    """把检索结果格式化成带出处的上下文，供模型引用。"""
    parts = []
    for i, c in enumerate(chunks, 1):
        parts.append(
            f"[{i}] 文件：{c['file']} 第{c['start_line']}-{c['end_line']}行（{c['heading']}）\n{c['text']}"
        )
    return "\n\n".join(parts)


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "build":
        print("构建索引：", build_index(force="--force" in sys.argv))
    elif cmd == "status":
        print("需要更新：" if is_stale() else "索引最新：")
        print(load_index().get("built_at", "无索引"))
    elif cmd == "search":
        q = " ".join(sys.argv[2:])
        for c in search(q):
            print(f"[{c['score']}] {c['file']}:{c['start_line']}-{c['end_line']} {c['heading']}")
