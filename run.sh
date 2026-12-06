#!/usr/bin/env bash
# Запуск мира «Новый мир ИИ». Смотреть: http://localhost:8765
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1
exec nice -n 10 python3 -m ainw.server "$@"
