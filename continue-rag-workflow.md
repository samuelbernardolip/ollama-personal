---
name: Compact Local RAG Workflow
description: Use the Local-CPU-RAG MCP server to keep context compact on 4GB/8GB GPUs.
alwaysApply: true
---

# Context Retrieval Rules

1. **Always search before reading whole files:** When answering questions about architecture, functions, or cross-file logic, call the `search_codebase` MCP tool first with a focused `query`. Do not pass `workspace_path` unless searching an external repository.
2. **Keep context compact:** Rely on the top 3 reranked chunks returned by `search_codebase` (`n_final=3`). Only read a full file if you need to edit lines outside the returned snippet.
3. **Automatic indexing:** Do not call `index_workspace` manually unless the user explicitly asks for a full rebuild; the background file watcher updates modified files automatically.

