FROM node:22-slim AS web
WORKDIR /web
COPY web/ .
RUN if [ -f package.json ]; then npm ci && npm run build; else mkdir -p dist; fi

FROM python:3.14-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install --no-cache-dir .
COPY --from=web /web/dist /app/web/dist
ENV OVERTURE_DATA_DIR=/data
EXPOSE 8000
CMD ["uvicorn", "overture.main:app", "--host", "0.0.0.0", "--port", "8000"]
