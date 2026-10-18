FROM python:3.14-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install --no-cache-dir .
# The UI is plain static files (no build step).
COPY web/ web/
ENV OVERTURE_DATA_DIR=/data
EXPOSE 8000
CMD ["uvicorn", "overture.main:app", "--host", "0.0.0.0", "--port", "8000"]
