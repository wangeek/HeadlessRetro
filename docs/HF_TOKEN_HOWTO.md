# 在 gyl 的 GPU 服务器上取得 HF token（给官方 SAM 3.1 / SAM 3 用）

2026-12-19 我们检查过服务器：`~/.cache/huggingface/token` 不存在、`huggingface-cli whoami` = Not logged in，
环境变量 / `.bashrc` / `api_keys.json`（只有 minimax/glm）里也没有 HF token。所以要新申请一个。
（下载 ungated 的 `vil-uob/sam3-litetext-s0` 不需要 token，已走 hf-mirror 下好了。）

## 1) 先有权限（gated，人工审批）

1. 浏览器登录 <https://huggingface.co>，打开 <https://huggingface.co/facebook/sam3.1>（SAM 3.1）
   以及 <https://huggingface.co/facebook/sam3>（SAM 3）→ 同意协议 + **Request access**。
2. 等 Meta 批准（gated: manual，可能几分钟到几天；账号邮箱要验证）。没批准前有 token 也会 403。
   许可：Meta SAM License（不是 MIT）；可商用但有军事/武器等禁用条款，需遵守。

## 2) 创建 token

浏览器：<https://huggingface.co/settings/tokens> → **Create new token** →
类型选 **Read**（或 fine-grained token 至少勾选对 gated repo 的 read；简单起见用 Read）；
复制以 `hf_` 开头的那串（只显示一次）。

## 3) 把它放到服务器的 huggingface 标准位置（不回显、不进 shell history）

在本地 Windows 终端 SSH 登录服务器（或直接 SSH 进服务器终端）后运行：

```bash
~/hrc_tools/samenv/bin/python - <<'PY'
import getpass, pathlib
p = pathlib.Path.home() / ".cache" / "huggingface" / "token"
p.parent.mkdir(parents=True, exist_ok=True)
tok = getpass.getpass("HF token (input hidden): ").strip()
assert tok.startswith("hf_"), "expected a token beginning with hf_"
p.write_text(tok)
p.chmod(0o600)
print("saved to", p)
PY
```

（`getpass` 不回显；不要用 `export HF_TOKEN=...` 直接敲在命令行——会进 history；也不要贴到聊天里。
想用 CLI 也行：`~/hrc_tools/samenv/bin/hf auth login --token "$TOKEN"`。）

## 4) 验证

```bash
~/hrc_tools/samenv/bin/hf auth whoami
# 预期：打印你的 HF 用户名

HF_ENDPOINT=https://hf-mirror.com ~/hrc_tools/samenv/bin/python - <<'PY'
from huggingface_hub import hf_hub_download, whoami
print("whoami:", whoami().get("name"))
print(hf_hub_download("facebook/sam3.1", "config.json"))   # 403 → 还没批准或无权限
PY
```

成功会返回一个本地路径。若仍 403：确认已收到授权邮件/页面显示 granted、token 类型是 Read、账号与申请的是同一个。
如果 hf-mirror 没带上 Authorization（少见），试直连 `huggingface.co`（可能慢，加大超时）：
`HF_HUB_DOWNLOAD_TIMEOUT=600 ~/hrc_tools/samenv/bin/python -c "from huggingface_hub import snapshot_download; print(snapshot_download('facebook/sam3.1'))"`。

验证通过后告诉我，我就可以装官方 SAM 3.1/SAM3 并替换/补充现在的 SAM3-LiteText-S0 后端
（官方 SAM 3.1 的 3.5GB 权重、848M，社区报告单图峰值可到 ~6GB，8GB 卡可能偏紧，届时实测）。
