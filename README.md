<p align="center">
  <img src="assets/ozek-icon-256.png" alt="Ozek logo" width="128" height="128" />
</p>

# Ozek (өзек)

[![CI](https://github.com/jaganov/ozek/actions/workflows/ci.yml/badge.svg)](https://github.com/jaganov/ozek/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-0.2.0-informational)](https://github.com/jaganov/ozek)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Apple%20Silicon-black)](#requirements)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

**A lightweight MLX inference runtime for local AI agents on Apple Silicon.**
Kazakh *өзек* — core / stem / essence.

One model slot, served over a local HTTP API (OpenAI-compatible chat + a simple `/v1/generate`), with a CLI, a Python API, and a web UI for managing models and configs. Built on [MLX](https://github.com/ml-explore/mlx) / [`mlx-lm`](https://github.com/ml-explore/mlx-lm).

- **Agents:** `POST /v1/chat/completions` (streaming), JSON output with schema, stop sequences, timeouts, cancel, busy → 503.
- **Models:** search Hugging Face, download with progress, convert HF → MLX (4/6/8-bit), suggested defaults per model.
- **Web UI** at `/ui/`: status, models, presets, jobs, logs — no YAML editing required.

## Quick start

```bash
brew install pipx                                   # once
pipx install git+https://github.com/jaganov/ozek.git

ozek-server --open                                  # → http://127.0.0.1:8787/ui/
```

In the web UI: **Hugging Face** → search or paste a model link → **Download** (or **Download & convert** for non-MLX checkpoints). A preset with sensible defaults is created for you in `~/.config/ozek/ozek.yml`; tweak it under **Config**.

Update with `pipx upgrade ozek`. `pipx` keeps Ozek in its own environment (Homebrew's Python refuses plain `pip install`); `uv tool install git+https://github.com/jaganov/ozek.git` works too. On first start nothing is downloaded until you pick a model.

Then call it like any OpenAI-style endpoint:

```bash
curl -s http://127.0.0.1:8787/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"preset":"<your-preset>","messages":[{"role":"user","content":"Hi!"}]}'
```

## Requirements

- Apple Silicon Mac (M1 or newer, any Pro / Max / Ultra), macOS 14+
- Python 3.11+ (native arm64)

**Not on a Mac?** Ozek isn't for you — on NVIDIA, a CUDA stack (llama.cpp / vLLM / Ollama) will be faster.

**Why MLX on a Mac:** decode is typically ~10–40% faster than llama.cpp Metal / Ollama-class stacks (model- and chip-dependent; prefill on long prompts can still favor llama.cpp). More unified memory → bigger models: Pro / Max / Ultra with 36–512 GB run large open-weight models in one box. See [Performance](#performance-apple-m2-pro-16-gb).

| | Larger local stacks | Ozek |
|---|---|---|
| Surface | chat apps, multi-model hubs | HTTP API + CLI + Python, admin web UI |
| Backend | llama.cpp / CUDA | **MLX** on Apple Silicon |
| Scope | many models, many OSes | one loaded model slot on a Mac |

Ozek is **stateless** across turns: the caller keeps `messages[]`, tools and planning. Memory and tool orchestration live in the agent, not the runtime.

## Web UI

`ozek-server` serves the UI on the same port: **http://127.0.0.1:8787/ui/** (`/` redirects there).

| Page | What you can do |
|---|---|
| Dashboard | Slot status (ready / busy / loading), load or unload a preset, memory + disk, tok/s and TTFT history |
| Models | Local folders + HF cache: format (**MLX** / **HF** / **GGUF**), quantization, architecture support, RAM fit, which presets use them; load, create preset, convert, delete |
| Hugging Face | Search (MLX-only filter, author, sort) or paste a link; review suggested defaults; download with progress; **Download & convert** HF → MLX |
| Jobs | Downloads, conversions and loads: progress, speed, ETA, live log, cancel |
| Config | Preset editor with per-field help, settings, raw YAML with live validation, backups |
| Playground | Chat with any preset (streaming, thinking / Harmony split, stats) |
| Logs · Help | Server, HTTP, generate and job logs; quick start and parameter reference |

Suggested defaults come from the model itself: sampling from `generation_config.json`, thinking / Harmony detection from the chat template, and `max_context_tokens` sized so the KV cache fits your memory.

Downloads and conversions go to `models_dir` (see [Config](#config)). Each save backs up the previous file to `.ozek-backups/`; form edits keep the config's leading comment block, the raw editor keeps everything.

**Security:** the admin API behind the UI (`/api/*`) accepts same-origin requests from loopback only. Binding to another host disables it unless you pass `--admin-token` (or `$OZEK_ADMIN_TOKEN`). `--no-ui` turns UI and admin API off; `/v1/*` is unaffected.

## Models

Ozek loads **MLX-format** weights (via `mlx-lm`) — not GGUF.

| Source | Example |
|---|---|
| Hugging Face / MLX Community id | `mlx-community/Qwen2.5-3B-Instruct-4bit` (downloads on first load into `~/.cache/huggingface/hub/`) |
| Local folder | `~/Models/Qwen2.5-3B-Instruct-4bit` |

**Converting** a regular Hugging Face checkpoint (BF16/FP16 safetensors): use **Download & convert** in the UI, or by hand:

```bash
python3 -m mlx_lm convert \
  --hf-path <org>/<model> \
  --mlx-path ~/Models/<model>-4bit \
  -q --q-bits 4 --q-group-size 64 \
  --trust-remote-code   # when the repo ships a custom tokenizer
```

On a 16 GB Mac, prefer 4-bit for 7–9B models; 8-bit for small models or quality A/B runs.

## Config

Config is YAML with named **presets** (model + sampling + output options). Edit it in the UI or by hand.

```bash
ozek init                          # → ~/.config/ozek/ozek.yml (starter presets)
ozek init --template llmjp         # LLM-jp thinking presets instead
ozek config -v                     # show what's resolved
ozek run summarize --prompt "KV cache in local LLMs"
```

```yaml
default_profile: qwen25-3b-4bit
max_context_tokens: 4096        # refuse prompts that would overflow RAM (HTTP 400, not swap)
models_dir: ~/Models            # UI downloads / conversions; relative → this file's folder
server: { host: 127.0.0.1, port: 8787 }

presets:
  summarize:
    model: mlx-community/Qwen2.5-3B-Instruct-4bit
    system: "Summarize in 3 bullet points."
    max_tokens: 256
    temperature: 0.3
    stop: ["\n\n\n"]
```

Preset keys: `model`, `profile`, `system`, `max_tokens`, `temperature`, `top_p`, `top_k`, `min_p`, `repetition_penalty`, `stop`, `think`, `final_only`, `reasoning_effort`, `stop_after_final`, `max_context_tokens`, `response_format`, `schema`, `timeout_s`, `seed`, `json_retries` (each is explained in the UI's Help page).

| File | Role |
|---|---|
| `~/.config/ozek/ozek.yml` | **Your config** (`ozek init`, or created by the UI on first save) |
| `./ozek.yml` / `./ozek.local.yml` | Per-project override, found first when you start in that folder (gitignored here) |
| `ozek/configs/ozek.example.yml` · `llmjp.example.yml` | Bundled starters (Qwen · LLM-jp), used until you have your own |

Search order: `--config` → `$OZEK_CONFIG` → `./ozek.local.yml` → `./ozek.yml` → `./configs/local.yml` → `~/.config/ozek/ozek.yml` → bundled example. Each save keeps a backup in `.ozek-backups/` next to the file.

### Built-in profiles (16 GB Mac)

| Profile | Model | Notes |
|---|---|---|
| `qwen25-3b-4bit` (**default**) | Qwen2.5-3B Instruct 4-bit | Fast, light — good agent default |
| `qwen25-7b-4bit` | Qwen2.5-7B Instruct 4-bit | Better quality, more memory |
| `qwen35-9b-4bit` | Qwen3.5-9B 4-bit | Heavier; watch memory pressure |
| `llmjp41-8b-thinking-4bit` | LLM-jp 4.1 8B Thinking 4-bit | Aliases `4bit` / `llmjp-4bit` |
| `llmjp41-8b-thinking-8bit` | LLM-jp 4.1 8B Thinking 8-bit | Aliases `8bit` / `llmjp-8bit` |

Any MLX model id or folder works via `model`.

## CLI

```bash
ozek generate --profile qwen25-3b-4bit --prompt "Explain KV cache in one sentence." --max-tokens 64
ozek generate --prompt "..." --json                 # full result + stats
ozek generate --prompt "..." --think | --raw | --reasoning-effort low
ozek generate --prompt "..." --stop "\n" --top-p 0.9 --top-k 40 --timeout 30 --seed 42
ozek run <preset> --prompt "..."                    # preset from ozek.yml
ozek config | profiles | info
```

## HTTP API

Default bind `127.0.0.1:8787`. `ozek-server --model <id> --port 8787` overrides the config.

| Method | Path | Notes |
|---|---|---|
| `GET` | `/health` | liveness + ready + busy |
| `GET` | `/v1/info` | model, busy, RSS, last generate stats, contract |
| `GET` | `/v1/contract` | field names + `finish_reason` values |
| `GET` | `/v1/profiles` · `/v1/presets` | built-in profiles · YAML presets |
| `POST` | `/v1/generate` | prompt + sampler + stop + optional `profile` / `preset` |
| `POST` | `/v1/chat/completions` | OpenAI-compatible subset; `stream: true` → SSE |
| `POST` | `/v1/cancel` | cancel the in-flight generate |

`/v1/generate` body (all optional except `prompt`; any preset key works, and `"preset": "<name>"` applies a preset first):

```json
{
  "prompt": "Return city and country for Tokyo.",
  "max_tokens": 64,
  "temperature": 0.0,
  "stop": ["\n", "###"],
  "system": "optional system prompt",
  "response_format": "json",
  "schema": {"type": "object", "properties": {"city": {"type": "string"}, "country": {"type": "string"}}},
  "timeout_s": 30,
  "json_retries": 1
}
```

- Busy slot → **HTTP 503** `{"code": "busy"}`. Over `max_context_tokens` → **HTTP 400** `{"code": "context_budget"}`.
- `finish_reason`: `length` · `stop` · `cancel` · `eos` · `timeout` · `final`. The last SSE chunk also carries `ozek_finish_reason`.
- Responses include `stats` (`prefill_tps`, `decode_tps`, TTFT) and echo `profile`.

### Structured JSON

`response_format: json` (or OpenAI-style `{"type":"json_object"}` / `{"type":"json_schema","json_schema":{"schema":{...}}}`) adds a prompt nudge and extracts JSON from the reply → `parsed` / `parse_error`. It is **not** constrained decoding; `json_retries` re-asks with a repair hint when parsing fails.

```bash
ozek generate --prompt "東京の都市と国" --response-json \
  --schema '{"type":"object","properties":{"city":{"type":"string"},"country":{"type":"string"}},"required":["city","country"]}'
```

### Thinking models (Harmony)

Thinking checkpoints such as LLM-jp wrap reasoning in Harmony channels (`<|channel|>analysis` … `final`). Ozek always parses them and by default returns only the **final** answer.

| Field / option | Meaning |
|---|---|
| `thinking` · `final` · `raw` | analysis channel · final channel · full text with markers |
| `final_only: false` / `--raw` | return everything |
| `reasoning_effort` | `low` · `medium` · `high` · `off` (best-effort) |
| `stop_after_final` | stop decoding when the final channel closes (`finish_reason=final`) |

## Python API

```python
from ozek import runtime

runtime.load("mlx-community/Qwen2.5-3B-Instruct-4bit")
result = runtime.generate(
    "Return city and country for Tokyo as JSON.",
    max_tokens=64,
    response_format="json",
    schema={"type": "object", "properties": {"city": {"type": "string"}, "country": {"type": "string"}}},
)
print(result.parsed)       # {'city': 'Tokyo', 'country': 'Japan'}
print(result.parse_error)  # None when parsing succeeded
```

## Example: LLM-jp 4.1 8B Thinking

MLX packs on the Hub: [`andeniel/llm-jp-4.1-8b-thinking-4bit-mlx`](https://huggingface.co/andeniel/llm-jp-4.1-8b-thinking-4bit-mlx) · [`…-8bit-mlx`](https://huggingface.co/andeniel/llm-jp-4.1-8b-thinking-8bit-mlx). Or convert the official [`llm-jp/llm-jp-4.1-8b-thinking`](https://huggingface.co/llm-jp/llm-jp-4.1-8b-thinking) yourself (UI: paste the link → Download & convert).

```bash
ozek init --template llmjp
ozek generate --profile llmjp41-8b-thinking-4bit --prompt "こんにちは"
ozek run llmjp-short --prompt "空は青い？"
```

Ozek loads with `trust_remote_code=True` so LLM-jp's custom tokenizer works without a prompt.

## Performance (Apple M2 Pro, 16 GB)

Single stream, warm runs on one machine; quantization, templates and samplers differ across stacks — treat as orientation. Short prompt, `max_tokens=64`, thinking off.

| Model | Runtime | generation tok/s | decode tok/s (wall) | TTFT | Peak mem |
|---|---|---:|---:|---:|---:|
| Qwen2.5-3B 4-bit | **Ozek** (MLX) | **78.5** | **73.3** | 0.58 s | 1.93 GB |
| | Ollama (llama.cpp Metal) | 70.4 | 67.2 | **0.30 s** | — |
| Qwen3.5-9B 4-bit | **Ozek** (MLX) | **~35** | **~35** | | |
| | Ollama | ~25 | ~26 | | |

## Development

```bash
git clone https://github.com/jaganov/ozek.git && cd ozek
python3 -m pip install -e .        # editable install; ozek-server now runs from this checkout

# Offline tests (CI runs these on Python 3.11–3.13 with PyYAML only — no MLX, no downloads)
python -m unittest discover -s tests -p 'test_unit.py'
python -m unittest discover -s tests -p 'test_admin.py'

# Live generate on Apple Silicon (loads the default model)
OZEK_LIVE=1 python -m unittest tests.test_live -v

# Web UI (Vue 3 + Vite, Node 18+)
cd webui && npm install
npm run dev     # http://localhost:5173/ui/ — proxies /api and /v1 to :8787 (override with OZEK_URL)
npm run build   # writes ozek/webui_dist (committed, so pip installs need no Node)
```

**Status:** alpha, `0.2.0`.

## License

MIT — free to use, fork, and ship.
