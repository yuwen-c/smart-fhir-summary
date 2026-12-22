FROM python:3.12-slim

# 安裝 uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 先複製相依設定檔，善用 Docker Layer Cache
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# 複製應用程式與靜態檔
COPY app ./app
COPY static ./static

# 建立 SQLite 資料夾（供 Volume 掛載持久化）
RUN mkdir -p /app/data

EXPOSE 8000

# 加上 --proxy-headers 讓 FastAPI 在 Tailscale Funnel (HTTPS) 後面能正確辨識 https 協定
CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
