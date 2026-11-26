#!/usr/bin/env bash
# Lambda(python3.12, arm64)용 패키지 폴더(build/lambda)를 만든다. zip 압축은 Terraform(archive_file)이 한다.
# 로컬 OS/파이썬 버전과 무관하게 Lambda용 바이너리 wheel(manylinux aarch64, cp312)을 받는다.
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-.venv/bin/python}"
OUT=build/lambda
rm -rf "$OUT"
mkdir -p "$OUT"

"$PY" -m pip install -q -r requirements.txt --target "$OUT" \
  --platform manylinux2014_aarch64 --implementation cp --python-version 3.12 \
  --only-binary=:all: --upgrade

# Lambda 런타임에 이미 있거나(boto3), 테스트/로컬 전용인 패키지는 제외해 용량을 줄인다.
# (requirements.txt를 단일 출처로 유지하려고 설치 후 지운다. build/ 안에서만 삭제)
for p in boto3 botocore s3transfer jmespath pytest _pytest pluggy iniconfig httpx httpcore h11 uvicorn; do
  rm -rf "$OUT/$p" "$OUT/$p"-*.dist-info
done
find "$OUT" -name "__pycache__" -type d -prune -exec rm -rf {} +

cp -r app "$OUT/app"
find "$OUT/app" -name "__pycache__" -type d -prune -exec rm -rf {} +
