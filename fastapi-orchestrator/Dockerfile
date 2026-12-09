FROM python:3.12-slim
WORKDIR /app

COPY fastapi-orchestrator/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY proto/ ./proto/
RUN mkdir -p generated && touch generated/__init__.py && \
    python -m grpc_tools.protoc -I./proto \
      --python_out=./generated \
      --grpc_python_out=./generated \
      ./proto/inventory.proto ./proto/insights.proto

COPY fastapi-orchestrator/app ./app
COPY fastapi-orchestrator/main.py .

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
