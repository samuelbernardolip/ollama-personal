# Local Codebase RAG and Antigravity Multi-Agent Orchestration Guide

An architectural guide and operational runbook for executing two-stage codebase Retrieval-Augmented Generation (RAG) in VS Code Continue and delegating multi-agent tasks to Google Antigravity across Model Context Protocol (MCP) provider endpoints.

---

## 1. System Architecture and the Decoupled Orchestration Model

High-density multi-agent development on consumer-grade hardware requires a strict architectural boundary between local context preparation and frontier cloud orchestration. When language model clients attempt to combine local repository retrieval, file editing, and multi-agent coordination on local hardware with limited video memory, severe performance degradations occur. In particular, configuring dozens of external Model Context Protocol (MCP) server definitions directly inside a local inference loop injects between 15,000 and 30,000 tokens of raw JavaScript Object Notation (JSON) tool schemas into the model prompt before any code is analyzed. On graphics processing units with 4 GB to 8 GB of VRAM, this schema overhead saturates the Key-Value (KV) cache, pushes model weights into system RAM, and causes severe generation slowdowns or malformed tool-calling syntax.

To resolve these physical constraints, the environment implements a decoupled, two-stage operational pipeline:

1. **Local Context Preparation (Continue Extension)**: The local workstation operates strictly in single-pass Chat mode. It uses dedicated Central Processing Unit (CPU) containers for vector embeddings and cross-encoder reranking, completely protecting GPU memory. Local quantized models process filtered source slices to produce structured, compact Markdown specifications without loading external tool schemas.
2. **Cloud Multi-Agent Orchestration (Google Antigravity)**: The generated Markdown specification is passed to Google Antigravity running on a flat-rate Google AI Pro subscription. Antigravity operates as the lead orchestrator, using large context windows and native tool-calling capabilities to delegate isolated subtasks across external MCP server agents without re-indexing raw repositories.

The following architectural matrix illustrates the functional separation of duties between the two platforms:

| Operational Dimension | Local Preparation Stage (Continue) | Cloud Orchestration Stage (Antigravity) |
| :--- | :--- | :--- |
| **Primary Runtime** | VS Code Continue Extension (`Continue.continue`) | Google Antigravity VS Code Extension (`Google.google-antigravity`) |
| **Compute Location** | Local Host (NVIDIA GPU + AMD Ryzen CPU) | Google AI Cloud Infrastructure via Antigravity Harness |
| **Model Tiers** | `qwen2.5-coder:3b` / `qwen2.5-coder:7b` (Ollama) | `gemini-4-hydrogen` / `gemini-3.1-pro` (Lead Orchestrator) |
| **VRAM Consumption** | GPU Dedicated Exclusively to Active Code Model | 0 MB Local GPU VRAM Consumed |
| **RAG Retrieval** | Local LanceDB + CPU Cross-Encoder Reranker | Ingests Consolidated Markdown Context Brief |
| **MCP Tool Overhead** | 0 Tokens (MCP Disabled or Bypassed in Continue) | Active 14-Server Unified MCP Mesh |
| **Billing Impact** | 100% Free Local Compute | Covered by Flat Monthly Google AI Pro Subscription |

---

## 2. Local Hardware Budgeting and RAG Service Stack

The local infrastructure accommodates two distinct hardware profiles: an HP Pavilion Gaming Laptop equipped with an AMD Ryzen 7 5800H processor (8 physical Zen 3 cores, 16 threads), 16 GiB DDR4 RAM, and an NVIDIA GeForce GTX 1650 Mobile GPU (4096 MiB VRAM); and an Office Workstation equipped with an AMD Ryzen 5 2400G processor, 32 GiB RAM, and an NVIDIA GeForce RTX 3050 GPU (8192 MiB VRAM).

To prevent memory contention, the software architecture establishes absolute isolation between the graphics processor and background retrieval services. Standard Ollama deployments attempt to load embedding models alongside generative coding models within the same GPU memory space. Under a 4 GB memory ceiling, loading the `nomic-embed-text` embedding model triggers immediate eviction of the coding LLM, forcing subsequent generation into CPU system memory.

### Service Port and Resource Allocation Matrix

The containerized stack divides responsibilities across three dedicated daemon endpoints to ensure clean concurrency:

| Service Container | Host Port | Execution Device | Memory Allocation | Architectural Role |
| :--- | :--- | :--- | :--- | :--- |
| `ollama` | `127.0.0.1:11434` | NVIDIA GPU (CUDA) | 2.5 GB – 5.2 GB VRAM | Active coding LLM for extraction, chat, and prompt generation |
| `ollama-embed-cpu` | `127.0.0.1:11435` | AMD CPU Only | 1.5 GB – 4.0 GB RAM | Background code vectorization via `nomic-embed-text` |
| `rerank-server` | `127.0.0.1:8080` | AMD CPU Only | ~1.1 GB System RAM | Fast cross-encoder candidate scoring via `BAAI/bge-reranker-base` |

### Containerized Stack Deployment (`docker-compose.yml`)

The multi-container configuration enforces hardware boundaries by denying GPU access to the embedding and reranking containers while tuning thread allocations to prevent operating system freezes:

```yaml
services:
  # 1. Primary GPU Inference Daemon (Port 11434)
  ollama:
    image: docker.io/ollama/ollama:latest
    container_name: ollama
    restart: unless-stopped
    ports:
      - "127.0.0.1:11434:11434"
    volumes:
      - /var/lib/ollama/data:/root/.ollama
    environment:
      - OLLAMA_KEEP_ALIVE=24h
      - OLLAMA_FLASH_ATTENTION=1
      - OLLAMA_KV_CACHE_TYPE=q8_0
      - OLLAMA_NUM_PARALLEL=1
      - OLLAMA_MAX_LOADED_MODELS=1
    deploy:
      resources:
        reservations:
          devices:
            - driver: cdi
              device_ids:
                - nvidia.com/gpu=all
              capabilities: [gpu]

  # 2. Dedicated CPU Embedding Daemon (Port 11435)
  ollama-embed-cpu:
    image: docker.io/ollama/ollama:latest
    container_name: ollama-embed-cpu
    restart: unless-stopped
    ports:
      - "127.0.0.1:11435:11434"
    volumes:
      - /var/lib/ollama/embed-data:/root/.ollama
    environment:
      - NVIDIA_VISIBLE_DEVICES=none
      - OLLAMA_NUM_GPU=0
      - OLLAMA_NUM_THREAD=8
      - OLLAMA_NUM_PARALLEL=2
      - OLLAMA_FLASH_ATTENTION=1
    deploy:
      resources:
        limits:
          memory: 4G

  # 3. CPU Cross-Encoder Reranking Microservice (Port 8080)
  rerank-server:
    build:
      context: .
      dockerfile: Dockerfile.reranker
    container_name: rerank-server
    restart: unless-stopped
    ports:
      - "127.0.0.1:8080:8080"
    volumes:
      - /var/lib/ollama/rerank-cache:/root/.cache/huggingface
    environment:
      - MODEL_NAME=BAAI/bge-reranker-base
      - OMP_NUM_THREADS=6
      - MKL_NUM_THREADS=6
    deploy:
      resources:
        limits:
          memory: 2.5G
```

The reranker microservice builds from an ultra-lean Dockerfile using the official CPU-only PyTorch wheel (`--index-url https://download.pytorch.org/whl/cpu`), avoiding the 4.5 GB download of unused CUDA and cuDNN libraries and ensuring build completion in under two minutes.

---

## 3. Continue Configuration and Two-Stage RAG Tuning

Continue manages repository semantic indexing through an embedded LanceDB vector database located on disk at `~/.continue/index/`. To maximize retrieval relevance while minimizing prompt length, the system uses two-stage retrieval augmented generation.

### The Mechanics of Two-Stage Codebase Retrieval

When a developer queries codebase context using the `@codebase` provider, Continue executes a multi-step pipeline:

1. **Initial Vector Search (`nRetrieve: 12`)**: Continue vectorizes the user's search query through the CPU embedding container on port `11435` and queries LanceDB, retrieving the top 12 candidate code snippets based on vector cosine distance.
2. **Cross-Encoder Scoring**: Vector similarity alone often fails on syntax-heavy source code because separate embeddings lose token-level interactions. Continue forwards all 12 candidate snippets alongside the original query to the local FastAPI reranker on port `8080`. The underlying cross-encoder model evaluates the query and document simultaneously across self-attention layers, computing an exact relevance probability between 0.0 and 1.0.
3. **Top-K Truncation (`nFinal: 3`)**: Continue sorts the candidate pool by cross-encoder score, discards the lower 9 candidates, and injects only the top 3 highest-ranking snippets into the active prompt context. This restricts retrieval context to approximately 1,500 tokens, preserving 80% of the model's context window for prompt instructions and code generation.

### Continue Configuration Specification (`~/.continue/config.yaml`)

The central configuration registers the CPU embedding engine, connects the TEI-compatible reranker, declares modern non-deprecated context providers, and specifies exact retrieval parameters:

```yaml
name: VSCode-Continue-Ollama-Hardware-RAG
version: 1.0.0
schema: v1

# Dedicated background embeddings running on CPU container (0 MB GPU VRAM)
embeddingsProvider:
  provider: ollama
  model: nomic-embed-text
  apiBase: http://127.0.0.1:11435
  maxEmbeddingChunkSize: 512

# Local FastAPI cross-encoder container matching HuggingFace TEI contract
rerankerProvider:
  provider: huggingface-tei
  model: BAAI/bge-reranker-base
  apiBase: http://localhost:8080

# Two-Stage Codebase Context Provider
context:
  - provider: file
  - provider: tree
  - provider: open
  - provider: diff
  - provider: codebase
    params:
      nRetrieve: 12
      nFinal: 3
      useReranking: true
```

Setting `maxEmbeddingChunkSize: 512` guarantees that individual code blocks remain tightly bounded around functional scopes, preventing chunk boundary fragmentation during vector search.

---

## 4. Operational Guidelines in Continue: Chat Mode and Context Distillation

Operational discipline inside the Continue interface determines whether the local hardware maintains responsive execution or succumbs to memory exhaustion.

### Mandatory Enforcement of Chat Mode

Developers must operate Continue exclusively in **Chat** mode. The extension's alternative **Agent** and **Plan** modes inject between 4,000 and 6,000 tokens of internal file-modification, directory traversal, and terminal-execution tool schemas into every prompt turn. Furthermore, these modes force local models into strict JSON tool-calling execution loops. 

On 3B and 7B parameter models, processing complex tool schemas consumes precious context space and frequently causes generation loops or malformed JSON payloads. In contrast, Chat mode dedicates 100% of the context window to source code and prompt instructions, executing single-pass completions without schema overhead.

### Directory Ingestion Without Context Provider Deprecations

Older Continue releases relied on `@Folder` or full directory scans that flooded vector stores with irrelevant build artifacts. In modern configurations, the recommended workflow combines file exclusions with explicit editor attachments:

1. **Workspace Filtering (`.continueignore`)**: Ensure a robust `.continueignore` file resides at the repository root. This prevents the vector embedder from indexing build directories (`dist/`, `build/`, `target/`), virtual environments (`.venv/`, `node_modules/`), image assets, lockfiles, and static test dumps.
2. **Selective Folder Ingestion**: In the VS Code Explorer sidebar, select 3 to 5 related source files (or a targeted subfolder containing fewer than 12,000 tokens). Right-click the selection and choose **Continue → Add to Chat**, or drag the folder directly into the Continue chat input panel. Continue expands the directory and attaches only allowable files as individual `@File` context tokens.

---

## 5. Local Model Selection and Generative Prompting

The generative stage transforms retrieved codebase chunks into an actionable brief for Antigravity. Model selection and completion parameters must match the local host's physical memory constraints.

### Hardware Model Profiles and Quantization Targets

The runtime parameters for local models ensure stability across both available machines:

| Operational Parameter | Laptop Profile (`Laptop-Worker-3B`) | Workstation Profile (`Office-Synthesizer-7B`) |
| :--- | :--- | :--- |
| **Model Weight Identifier** | `qwen2.5-coder:3b-instruct-q8_0` | `qwen2.5-coder:7b-instruct-q4_K_M` |
| **Physical VRAM Target** | ~2.8 GB VRAM (100% GPU Resident) | ~5.2 GB VRAM (Leaves 2.8 GB GPU Headroom) |
| **Context Window Size** | 16,384 tokens | 16,384 tokens |
| **Sampling Temperature** | 0.1 (Strict Determinism) | 0.1 (Strict Determinism) |
| **Maximum Generation Tokens** | 2,048 tokens | 4,096 tokens |
| **Thinking-Token Strategy** | Zero Thinking Overhead (No `<think>` tokens) | Reasoning-Capable Architectural Distillation |
| **Generation Throughput** | 40 – 60 tokens per second | 25 – 35 tokens per second |

On the laptop's 4 GB GPU, `Laptop-Worker-3B` (`qwen2.5-coder:3b-instruct-q8_0`) occupies approximately 2.8 GB of VRAM. Paired with `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0`, the entire model and its 16K KV cache fit inside physical VRAM, sustaining fast generation without spilling into system RAM. The model runs with zero thinking-token overhead, avoiding unnecessary internal reasoning tokens.

On the workstation's 8 GB GPU, `Office-Synthesizer-7B` (`qwen2.5-coder:7b-instruct-q4_K_M`) occupies 5.2 GB of VRAM. This leaves approximately 2.8 GB of headroom for extended 16K to 32K context operations, enabling reasoning-capable distillation across multi-repository dependencies.

### Generative Slash Commands in Continue

Two specialized generative prompts are configured under the `prompts:` array in `~/.continue/config.yaml`. When invoked alongside `@codebase`, Continue retrieves the top `nFinal: 3` reranked chunks and binds them directly into the `{{{ input }}}` template tag.

#### Laptop Profile: `/antigravity-spec-laptop`

Designed for rapid, zero-overhead generation on the 4 GB GTX 1650:

```yaml
prompts:
  - name: antigravity-spec-laptop
    description: "Generate Antigravity orchestration brief via Local RAG (Zero Thinking Overhead, 4GB VRAM)"
    prompt: |
      You are a technical lead preparing a strict, token-efficient execution brief for the Google Antigravity orchestrator.
      Analyze ONLY the retrieved codebase and documentation context below (reranked chunks). Do not invent file paths, symbols, or APIs.
      Output ONLY a copy-pasteable prompt for Antigravity structured exactly as follows (no thinking tags, no conversational fluff):

      ### 1. Goal & Grounded Scope
      - **Objective**: [1 clear sentence defining the deliverable]
      - **Target Files & Lines**: [Exact file paths and line ranges from retrieved context]
      - **Constraints**: [Key API signatures, versions, or library rules]

      ### 2. Multi-Agent MCP Routing Plan (Cost-Optimized)
      Instruct the Antigravity Orchestrator (`gemini-3.1-pro` flat-rate default, or `gemini-4-hydrogen`) to execute sequentially:
      - **Stage 1 — Architecture & Edge-Case Check (Deep Reasoning)**:
        - Delegate via MCP to: `claude-gcp` (`claude-fable-5-2`) or `google-cloud` (`gemini-4-carbon-medium`).
        - Rule: Pass ONLY file signatures and error logs; require a bulleted diff plan (<250 words).
      - **Stage 2 — Implementation (Coding)**:
        - Delegate via MCP to: `openai-codex-plus` (`ask_codex`) or `github-models` (model `auto` / `claude-sonnet-5.5`).
        - Rule: Apply exact edits to the target files in Section 1.
      - **Stage 3 — Tests & Verification (Quota-Saving)**:
        - Delegate via MCP to: `github-models` (model `auto` via Copilot quota) or `gitlab-com` / `gitlab-lip` CI tools.
        - Rule: Generate unit tests and verify build.

      ### 3. Exit Criteria
      - [Exact test or build command to run]
      - **Token Guardrail**: Pass only diffs and outlines between MCP subagents—never full raw files.

      User Request: {{{ input }}}
```

#### Workstation Profile: `/antigravity-spec-workstation`

Designed for deep synthesis on the 8 GB RTX 3050, incorporating local cache verification and dynamic model selection:

```yaml
prompts:
  - name: antigravity-spec-workstation
    description: "Generate dynamic, cache-aware MCP orchestration brief via Local RAG (Reasoning Distillation, 8GB VRAM)"
    prompt: |
      You are a principal technical architect preparing a token-minimized, cache-aware execution brief for Google Antigravity.
      Analyze ONLY the retrieved codebase and documentation context below (reranked chunks). Do not invent file paths, symbols, or APIs.

      Output ONLY a copy-pasteable prompt for Antigravity structured exactly as follows:

      ### 1. Grounded Task Context (From Local RAG)
      - **Objective**: [1 clear sentence defining the exact deliverable]
      - **Target Files & Line Ranges**: [Exact paths, functions, and lines from retrieved context]
      - **Technical & Doc Constraints**: [Required API signatures, schemas, or library rules]
      - **Task Profile**:
        - *Work Type*: [Boilerplate/CRUD | Focused Feature | Complex Refactor/Bugfix | System Architecture | Docs/Tests]
        - *Complexity & Reasoning Depth*: [Low | Medium | High]
        - *Expected Output Volume*: [Low (<300 tokens) | Medium (300–1,500 tokens) | High (>1,500 tokens)]

      ### 2. Phase 0: MCP Model Discovery & Local Cache Check
      Before routing any subtasks, execute this zero-waste discovery step:
      1. Check if `.agents/mcp_models_cache.json` exists in the workspace and is **less than 24 hours old**.
      2. **If valid cache exists**: Read `.agents/mcp_models_cache.json` directly and skip querying MCP servers.
      3. **If missing or stale**: Query each active MCP server (`github-models`, `openai-codex-api`, `claude-gcp`, `google-cloud`) for currently available model IDs, context limits, and pricing tiers. Save the normalized result to `.agents/mcp_models_cache.json`.

      ### 3. Dynamic Cost-to-Capability Routing Matrix
      Using the verified models, select the optimal model per stage based on Task Type × Output Volume × Cost Ratio:
      - **Orchestration & Routing**: `gemini-3.1-pro` (Antigravity default flat-rate) or `gemini-4-hydrogen`. Pass diffs/IDs only, never raw files.
      - **Deep Reasoning / Complex Refactor (Conditional)**: `claude-gcp` (`claude-fable-5-2`) or `google-cloud` (`gemini-4-carbon-medium`). Output capped at <250 tokens diff plan.
      - **Focused Code Implementation**: `gpt-5.3-codex` via `openai-codex-plus` or `github-models` (model `auto` for discounted routing). Keep prompt <272K tokens.
      - **Docs & Test Generation (2-Step Split)**:
        - *Step A (Planner)*: `gemini-3.8-flash` emits <150-token outline of test cases and doc sections.
        - *Step B (Writer)*: `github-models` (Copilot quota, $0 marginal) or cheapest writer expands full Markdown docs and tests.

      ### 4. Execution & Verification Protocol
      1. **Dynamic Selection Log**: Print a compact 4-line summary mapping each stage to the chosen model and justification.
      2. **Sequential Execution**: Run only stages required by the Task Profile.
      3. **Verify & Self-Heal**: Run [exact test or build command]. Route stack traces to coder subagent; escalate to reasoning model only if initial fix fails.
      4. **Hygiene**: Ensure `.agents/mcp_models_cache.json` is listed in both `.gitignore` and `.continueignore`.

      User Request: {{{ input }}}
```

---

## 6. Generating the Specification Markdown File

When tackling complex refactoring or cross-repository migrations, developers execute a three-phase extraction procedure in Continue Chat:

### Phase 1: Local File Extraction (`/digest`)

For repositories exceeding 12,000 tokens, avoid ingesting the entire directory at once. Select 3 to 5 related files (such as CI pipeline definitions, Dockerfiles, or build manifests), open Continue Chat (`Ctrl+L`), and run `/digest`. Save the condensed summary into a local directory:

* `migration-prep/01-ci-pipeline.md`
* `migration-prep/02-verification-logic.md`
* `migration-prep/03-ansible-deployment.md`

Click the new session icon (`+`) between batches to flush the KV cache.

### Phase 2: Master Consolidation (`/synthesize`)

Open a fresh Chat session (`+`). Attach only the generated markdown digests using direct `@File` tags:

```text
@File migration-prep/01-ci-pipeline.md @File migration-prep/02-verification-logic.md @File migration-prep/03-ansible-deployment.md
```

Execute the `/synthesize` slash command. The local model merges technical specifics, environment variables, dependencies, and architectural bottlenecks into a unified master specification:

```text
migration-prep/MASTER_ARCHITECTURE_SPEC.md
```

The resulting specification remains strictly bounded under 12,000 words (~16,000 tokens), allowing any frontier cloud model to ingest the entire system context in a single request.

### Phase 3: Generating the Antigravity Brief

In Continue Chat, invoke codebase search combined with the generative slash command:

```text
@codebase /antigravity-spec-laptop Refactor the Jenkins quality verification pipeline to containerized GitHub Actions
```

Continue extracts the top 3 reranked chunks via the CPU reranker, binds them to `{{{ input }}}`, and outputs the formatted, copy-pasteable execution brief.

---

## 7. Google Antigravity Setup and Environment Configuration

Google Antigravity serves as the frontier multi-agent orchestrator. Proper configuration ensures Antigravity operates on flat-rate consumer subscriptions while accessing enterprise subagents via isolated MCP child processes.

### Resolving Authentication Conflicts

Antigravity supports two mutually exclusive global authentication modes:

* **Consumer Google AI Pro OAuth**: Authenticates via browser single sign-on (SSO), storing tokens in `~/.gemini/`. This grants flat-rate monthly access to `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-argon`, and `gemini-3.1-pro` at zero marginal token cost.
* **Google Cloud Application Default Credentials (ADC)**: Authenticates via `gcloud auth application-default login`, storing tokens in `~/.config/gcloud/`. When enabled globally via `"enableAdc": true` or `AGY_ADC_AUTH=true`, all interactive chats and edits are billed per-token against your Google Cloud project.

To prevent accidental project billing during routine development, configure Antigravity's primary settings file (`~/.gemini/config/config.json`) to force consumer authentication:

```json
{
  "userSettings": {
    "enableAdc": false
  }
}
```

Enterprise models (such as `gemini-4-carbon` and `claude-opus-5-5`) are accessed strictly through local MCP bridge wrappers. These wrappers inject `AGY_ADC_AUTH=true` exclusively into isolated child subprocesses, restricting metered GCP billing to explicit subagent tool invocations.

### Antigravity Configuration File Locations

Depending on the extension release channel, Antigravity checks either `~/.gemini/config/mcp_config.json` or `~/.gemini/antigravity/mcp_config.json`. To maintain compatibility across extension updates, establish a persistent filesystem symlink:

```bash
mkdir -p ~/.gemini/config ~/.gemini/antigravity
ln -sf ~/.gemini/config/mcp_config.json ~/.gemini/antigravity/mcp_config.json
```

---

## 8. Multi-Agent MCP Server Mesh and Available Provider Agents

The Antigravity MCP configuration connects the orchestrator to a unified mesh of 14 specialized server endpoints across five AI providers, local retrieval engines, and source control platforms.

### Complete Unified Antigravity Configuration (`~/.gemini/config/mcp_config.json`)

```json
{
  "mcpServers": {
    "google-pro": {
      "command": "/home/YOUR_USERNAME/.local/bin/google-pro-mcp"
    },
    "google-cloud": {
      "command": "/home/YOUR_USERNAME/.local/bin/google-cloud-mcp",
      "env": {
        "GOOGLE_CLOUD_PROJECT": "YOUR_GCP_PROJECT_ID",
        "GOOGLE_CLOUD_LOCATION": "global"
      }
    },
    "claude-gcp": {
      "command": "/home/YOUR_USERNAME/.local/bin/claude-gcp-mcp",
      "env": {
        "CLAUDE_CONFIG_DIR": "/home/YOUR_USERNAME/.claude-gcp",
        "CLAUDE_CODE_USE_VERTEX": "1",
        "CLOUD_ML_REGION": "global",
        "ANTHROPIC_VERTEX_PROJECT_ID": "YOUR_GCP_PROJECT_ID"
      }
    },
    "claude-teams": {
      "command": "/usr/bin/claude",
      "args": ["mcp", "serve"],
      "env": {
        "CLAUDE_CONFIG_DIR": "/home/YOUR_USERNAME/.claude"
      }
    },
    "openai-codex-plus": {
      "command": "/home/YOUR_USERNAME/.local/bin/codex-mcp-bridge",
      "env": {
        "CODEX_HOME": "/home/YOUR_USERNAME/.codex"
      }
    },
    "openai-codex-api": {
      "command": "/home/YOUR_USERNAME/.local/bin/codex-mcp-bridge",
      "env": {
        "CODEX_HOME": "/home/YOUR_USERNAME/.codex-api"
      }
    },
    "github-mcp": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {
        "GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_PERSONAL_ACCESS_TOKEN}"
      }
    },
    "github-models": {
      "command": "sh",
      "args": [
        "-c",
        "set -a && [ -f \"$HOME/.gemini/.env\" ] && . \"$HOME/.gemini/.env\"; [ -f \"$HOME/.config/antigravity-mcp/github-models.env\" ] && . \"$HOME/.config/antigravity-mcp/github-models.env\"; set +a && exec /home/YOUR_USERNAME/.local/bin/github-models-mcp"
      ]
    },
    "continue-rag": {
      "command": "/home/YOUR_USERNAME/.local/bin/continue-rag-mcp"
    },
    "gitlab-com": {
      "command": "sh",
      "args": [
        "-c",
        "set -a && [ -f \"$HOME/.config/antigravity-mcp/gitlab-com.env\" ] && . \"$HOME/.config/antigravity-mcp/gitlab-com.env\"; set +a && exec npx -y mcp-remote https://gitlab.com/api/v4/mcp --header \"Authorization: Bearer $GITLAB_PERSONAL_ACCESS_TOKEN\" --header \"X-Gitlab-Enabled-Mcp-Server-Toolsets:core,merge_requests,work_items,repository,ci,wikis,code_security\" --header \"X-Gitlab-Mcp-Server-Tool-Name-Prefix:glcom_\""
      ]
    },
    "gitlab-lip": {
      "command": "sh",
      "args": [
        "-c",
        "set -a && [ -f \"$HOME/.config/antigravity-mcp/gitlab-lip.env\" ] && . \"$HOME/.config/antigravity-mcp/gitlab-lip.env\"; set +a && exec npx -y mcp-remote https://gitlab.lip.pt/api/v4/mcp --header \"Authorization: Bearer $GITLAB_PERSONAL_ACCESS_TOKEN\" --header \"X-Gitlab-Enabled-Mcp-Server-Toolsets:core,merge_requests,work_items,repository,ci,wikis,code_security\" --header \"X-Gitlab-Mcp-Server-Tool-Name-Prefix:gllip_\""
      ]
    },
    "gitlab-admin-lip": {
      "command": "sh",
      "args": [
        "-c",
        "set -a && [ -f \"$HOME/.config/antigravity-mcp/gitlab-admin-lip.env\" ] && . \"$HOME/.config/antigravity-mcp/gitlab-admin-lip.env\"; set +a && exec npx -y mcp-remote https://gitlab-admin.lip.pt/api/v4/mcp --header \"Authorization: Bearer $GITLAB_PERSONAL_ACCESS_TOKEN\" --header \"X-Gitlab-Enabled-Mcp-Server-Toolsets:core,merge_requests,work_items,repository,ci,wikis,code_security\" --header \"X-Gitlab-Mcp-Server-Tool-Name-Prefix:gladminlip_\""
      ]
    },
    "gitlab-acnca": {
      "command": "sh",
      "args": [
        "-c",
        "set -a && . \"$HOME/.config/antigravity-mcp/gitlab-acnca.env\" && set +a && exec npx -y @zereight/mcp-gitlab"
      ]
    },
    "gitlab-admin-acnca": {
      "command": "sh",
      "args": [
        "-c",
        "set -a && . \"$HOME/.config/antigravity-mcp/gitlab-admin-acnca.env\" && set +a && exec npx -y @zereight/mcp-gitlab"
      ]
    }
  }
}
```

### Available Agents, Tool Endpoints, and Model Catalogs

Every language-model bridge implements dynamic runtime discovery, local disk-backed JSON caching with a 3,600-second time-to-live (TTL), and on-demand cache invalidation via `{"refresh": true}`:

| MCP Server Identifier | Executable Bridge Script | Primary Exposed Tools | Target Models & Capabilities |
| :--- | :--- | :--- | :--- |
| `google-pro` | `google-pro-mcp.py` | `ask_google_pro_model`<br>`list_google_pro_models` | `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-argon`, `gemini-3.1-pro`, `gemini-3.8-flash`, `claude-sonnet-5-5`, `claude-opus-5-5` |
| `google-cloud` | `google-cloud-mcp.py` | `ask_google_cloud_model`<br>`list_google_cloud_models` | `gemini-4-carbon-medium`, `gemini-4-carbon-high`, `gemini-4-carbon-low`, `claude-opus-5-5`, `claude-sonnet-5-5` via Vertex ADC |
| `claude-gcp` | `claude-gcp-mcp.py` | `ask_claude_gcp_model`<br>`list_claude_gcp_models` | `claude-fable-5-2`, `claude-sonnet-5-5`, `claude-opus-5-5` on Google Cloud Model Garden |
| `claude-teams` | `/usr/bin/claude` | Standard Claude Code Tools | Corporate Anthropic Teams seat license via official CLI stdio mode |
| `openai-codex-plus` | `codex-mcp-bridge.py` | `ask_codex`<br>`list_codex_models` | `gpt-5.3-codex`, `gpt-6.1`, `gpt-5.3-codex-mini`, `o3` via ChatGPT Plus subscription |
| `openai-codex-api` | `codex-mcp-bridge.py` | `ask_codex`<br>`list_codex_models` | Identical model roster routed via on-demand pay-as-you-go API key |
| `github-models` | `github-models-mcp.py` | `ask_github_model`<br>`list_github_models` | `claude-sonnet-5.5`, `grok-4.7`, `mai-code-2`, `mai-code-2-flash`, `openai/gpt-4o`, `auto` |
| `continue-rag` | `continue-rag-mcp.py` | `search_codebase`<br>`get_file_context` | Queries local LanceDB vectors + Port 8080 CPU reranker for live codebase lookup |
| `github-mcp` | `@modelcontextprotocol/server-github` | GitHub REST/GraphQL Tools | Repository issues, pull requests, file commits, branch operations |
| `gitlab-*` (5x) | `mcp-remote` / `@zereight/mcp-gitlab` | Prefixed GitLab API Tools | Full project management across SaaS, LIP production, and legacy instances |

### Protocol Handshake and Recursion Safeguards

When `agy` is invoked from within a bridge script, a subprocess that reads `~/.gemini/config/mcp_config.json` can recursively attempt to spawn the bridge, causing a child-parent deadlock that stalls after 30 seconds.

To eliminate this vulnerability, `google-pro-mcp.py` and `google-cloud-mcp.py` isolate their execution environments inside dedicated directories (`~/.gemini/antigravity-pro-sandbox` and `~/.gemini/antigravity-mcp-sandbox`). These sandboxes maintain symlinks to necessary credentials (`oauth_credentials.json` or `application_default_credentials.json`) but omit `mcp_config.json`, guaranteeing clean single-pass execution.

---

## 9. End-to-End Orchestration Execution and Verification Lifecycle

Once the local Continue RAG pipeline outputs the execution brief, the developer initiates the cloud orchestration phase in Antigravity.

### Step 1: Verify MCP Server Health in Antigravity

Before submitting complex tasks, confirm that all 14 MCP servers are active:

1. In VS Code, open the Antigravity chat panel by clicking the Antigravity icon in the Activity Bar or pressing `Ctrl+L`.
2. In the chat prompt input, type `/mcp` and press `Enter`.
3. Verify that all 14 configured servers display green connection status rings.
4. If any server displays an amber or red ring, reload the VS Code window (`Ctrl+Shift+P` → `Developer: Reload Window`) to re-initialize the JSON-RPC communication channels.

### Step 2: Ingest the Specification Brief

In the Antigravity chat prompt, paste the execution brief generated by Continue. Set the main conversational model dropdown to **Gemini 4 Hydrogen** or **Gemini 3.1 Pro**. Because the extension runs under consumer Google AI Pro authentication, the orchestrator consumes zero metered GCP tokens.

### Step 3: Sequential Multi-Agent Execution Lifecycle

The orchestrator coordinates subtasks sequentially, passing only compact diffs, interface signatures, and structured outlines between subagents:

1. **Stage 1 — Architectural Design & Edge-Case Audit**: The orchestrator invokes `claude-gcp` (using `claude-fable-5-2`) or `google-cloud` (using `gemini-4-carbon-medium`). The tool receives only target file signatures and constraints, returning a structured markdown migration plan capped at 250 words.
   * *Sample Orchestrator Invocation*:
     ```text
     Ask claude-gcp (using tool ask_claude_gcp_model with model claude-fable-5-2) to audit the Jenkins verification pipeline interface in MASTER_ARCHITECTURE_SPEC.md and produce a bulleted diff plan under 250 words.
     ```
2. **Stage 2 — Concrete Implementation**: The orchestrator passes the Stage 1 specification to `openai-codex-plus` (calling `ask_codex` with `gpt-5.3-codex`) or `github-models` (using `auto` discount routing). The subagent generates implementation code for the specified files without reading unrelated project directories.
   * *Sample Orchestrator Invocation*:
     ```text
     Ask openai-codex-plus (using tool ask_codex with model gpt-5.3-codex) to implement the container matrix workflow defined in Stage 1 for .github/workflows/verify.yml.
     ```
3. **Stage 3 — Test Generation & Verification**: The orchestrator delegates test creation to `github-models` under flat-rate Copilot quota. The subagent generates unit tests matching the new code.
   * *Sample Orchestrator Invocation*:
     ```text
     Ask github-models (using tool ask_github_model with model auto) to generate pytest unit tests covering the new container matrix edge cases.
     ```
4. **Final Delivery & Workspace Verification**: The orchestrator executes the terminal test suite, verifies that all assertions pass, and compiles the final deliverable into `MIGRATION_ROADMAP.md` in the project root.

By maintaining this separation between local RAG distillation and cloud subagent delegation, developers achieve comprehensive architectural modernization across complex codebases while minimizing both hardware memory pressure and API token expenditure.
