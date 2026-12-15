#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "=== 1. Deteniendo servidor local ==="
pkill -f "python3 server.py" 2>/dev/null || true

echo "=== 2. Eliminando modelo nemotron-mini de Ollama ==="
if command -v ollama >/dev/null 2>&1; then
  if curl -s http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    ollama rm nemotron-mini 2>/dev/null || true
  fi
fi

echo "=== 3. Deteniendo Ollama ==="
pkill -f "ollama" 2>/dev/null || true

echo "=== 4. Eliminando datos locales (chats y recuerdos) ==="
rm -rf data/

echo "Todo detenido y eliminado."
