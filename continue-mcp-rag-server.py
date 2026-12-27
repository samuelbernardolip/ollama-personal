import os
import json
import time
import hashlib
import threading
from pathlib import Path
import numpy as np
import httpx
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("local-cpu-rag")

EMBED_URL = os.getenv(
    "OLLAMA_EMBED_URL", "http://127.0.0.1:11435/api/embeddings"
)
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
RERANK_URL = os.getenv("RERANK_URL", "http://localhost:8080/rerank")

IGNORE_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", ".continue"}
ALLOWED_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go", ".c", ".cpp", ".h", ".java", ".sh", ".yaml", ".yml", ".md"}

_lock = threading.Lock()
_watched_roots: set[str] = set()

def resolve_root(workspace_path: str | None) -> Path:
    if workspace_path and Path(workspace_path).exists():
        return Path(workspace_path).resolve()
    env_ws = os.environ.get("WORKSPACE_PATH")
    if env_ws and Path(env_ws).exists():
        return Path(env_ws).resolve()
    return Path.cwd().resolve()

def chunk_text(text: str, chunk_size: int = 1200, overlap: int = 200) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + chunk_size])
        start += chunk_size - overlap
    return chunks

def get_embedding(client: httpx.Client, text: str) -> list[float]:
    resp = client.post(EMBED_URL, json={"model": EMBED_MODEL, "prompt": text}, timeout=30.0)
    resp.raise_for_status()
    return resp.json()["embedding"]

def get_cache_path(root: Path) -> Path:
    h = hashlib.sha256(str(root).encode()).hexdigest()[:12]
    cache_dir = Path.home() / ".continue" / "mcp-rag" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"{h}.json"

def embed_single_file(client: httpx.Client, root: Path, fpath: Path) -> list[dict]:
    if not fpath.exists() or fpath.suffix.lower() not in ALLOWED_EXTS:
        return []
    if any(part in IGNORE_DIRS for part in fpath.relative_to(root).parts):
        return []
    try:
        content = fpath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []

    rel_path = str(fpath.relative_to(root))
    file_records = []
    for idx, chunk in enumerate(chunk_text(content)):
        if not chunk.strip():
            continue
        emb = get_embedding(client, f"File: {rel_path}\n{chunk}")
        file_records.append({
            "file": rel_path,
            "chunk_id": idx,
            "text": chunk,
            "embedding": emb
        })
    return file_records

class DebouncedRepoHandler(FileSystemEventHandler):
    def __init__(self, root: Path):
        self.root = root
        self.pending: set[Path] = set()
        self.timer: threading.Timer | None = None
        self.timer_lock = threading.Lock()

    def on_any_event(self, event):
        if event.is_directory:
            return
        fpath = Path(event.src_path).resolve()
        if fpath.suffix.lower() not in ALLOWED_EXTS:
            return
        try:
            if any(part in IGNORE_DIRS for part in fpath.relative_to(self.root).parts):
                return
        except ValueError:
            return

        with self.timer_lock:
            self.pending.add(fpath)
            if self.timer:
                self.timer.cancel()
            # Wait 2.0s after last save before re-embedding on CPU
            self.timer = threading.Timer(2.0, self._flush)
            self.timer.daemon = True
            self.timer.start()

    def _flush(self):
        with self.timer_lock:
            files_to_update = list(self.pending)
            self.pending.clear()

        cache_file = get_cache_path(self.root)
        with _lock:
            records = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else []
            rel_targets = {str(f.relative_to(self.root)) for f in files_to_update}
            records = [r for r in records if r["file"] not in rel_targets]

            with httpx.Client() as client:
                for fpath in files_to_update:
                    records.extend(embed_single_file(client, self.root, fpath))

            cache_file.write_text(json.dumps(records), encoding="utf-8")

def ensure_watcher(root: Path):
    key = str(root)
    if key in _watched_roots:
        return
    _watched_roots.add(key)
    observer = Observer()
    observer.schedule(DebouncedRepoHandler(root), key, recursive=True)
    observer.daemon = True
    observer.start()

@mcp.tool()
def index_workspace(workspace_path: str = "") -> str:
    """Perform a full index of the workspace and start automatic file watching."""
    root = resolve_root(workspace_path)
    ensure_watcher(root)

    records = []
    with httpx.Client() as client:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
            for fname in filenames:
                records.extend(embed_single_file(client, root, Path(dirpath) / fname))

    with _lock:
        get_cache_path(root).write_text(json.dumps(records), encoding="utf-8")
    return f"Indexed {len(records)} chunks in {root} (inotify auto-sync active)."

@mcp.tool()
def search_codebase(query: str, workspace_path: str = "", n_retrieve: int = 12, n_final: int = 3) -> str:
    """Search the workspace using CPU embeddings and TEI reranking to return top compact snippets."""
    root = resolve_root(workspace_path)
    ensure_watcher(root)
    cache_file = get_cache_path(root)

    if not cache_file.exists():
        index_workspace(str(root))

    with _lock:
        records = json.loads(cache_file.read_text(encoding="utf-8"))
    if not records:
        return "No indexed code chunks found."

    with httpx.Client() as client:
        q_emb = np.array(get_embedding(client, query), dtype=np.float32)
        q_norm = np.linalg.norm(q_emb)

        scored = []
        for rec in records:
            vec = np.array(rec["embedding"], dtype=np.float32)
            sim = float(np.dot(q_emb, vec) / (q_norm * np.linalg.norm(vec) + 1e-9))
            scored.append((sim, rec))

        scored.sort(key=lambda x: x, reverse=True)
        top_candidates = [item for item in scored[:n_retrieve]]

        texts = [f"File: {c['file']}\n{c['text']}" for c in top_candidates]
        rerank_resp = client.post(
            RERANK_URL,
            json={"query": query, "texts": texts, "truncate": True},
            timeout=30.0
        )
        rerank_resp.raise_for_status()
        ranked = sorted(rerank_resp.json(), key=lambda x: x["score"], reverse=True)[:n_final]

    output = []
    for item in ranked:
        cand = top_candidates[item["index"]]
        output.append(f"### {cand['file']} (score: {item['score']:.3f})\n```\n{cand['text']}\n```")
    return "\n\n".join(output)

if __name__ == "__main__":
    mcp.run(transport="stdio")

