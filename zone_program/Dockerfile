FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir pycryptodome

# wwspecapisdk.so 需从官方 SDK 包中放入本目录后再构建
# 注意：python:3.12 镜像请使用 wwspecapisdk.py312.so 改名为 wwspecapisdk.so
COPY wwspecapisdk.so /app/wwspecapisdk.so
COPY server.py /app/server.py

ENV SPEC_PORT=8080
EXPOSE 8080
CMD ["python", "server.py"]
