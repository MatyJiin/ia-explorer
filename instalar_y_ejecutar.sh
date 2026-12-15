#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "=== 1. Verificando Ollama ==="
if ! command -v ollama >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "Instalando Ollama con Homebrew..."
    brew install ollama
  else
    echo "Ollama no está instalado. Descárgalo desde https://ollama.com/download"
    exit 1
  fi
fi

if ! curl -s http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Iniciando Ollama en segundo plano..."
  nohup ollama serve >/tmp/ollama.log 2>&1 &
  sleep 3
fi

echo "=== 2. Descargando NVIDIA Nemotron (nemotron-mini) ==="
ollama pull nemotron-mini

echo "=== 3. Iniciando servidor local ==="
echo "Abriendo en http://127.0.0.1:8000 (Ctrl+C para detener)"
python3 server.py
