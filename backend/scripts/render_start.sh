#!/bin/sh
# Старт на Render: прво шемата, потоа апликацијата.
#
# Зошто овде, а не во `preDeployCommand`: на бесплатниот план Render не нуди
# pre-deploy команда. Без неа новата верзија би можела да зборува со стара
# шема - токму тоа што compose-от го решава со одделен `migrate` сервис.
#
# Alembic е идемпотентен: кога базата е веќе на head, ова е неколку секунди.
set -e

echo "Миграции: alembic upgrade head"
alembic upgrade head

echo "Стартувам на порта ${PORT:-8000}"
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --proxy-headers \
    --forwarded-allow-ips '*'
