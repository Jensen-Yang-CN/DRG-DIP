#!/bin/bash
set -e

mkdir -p /logs
cd /app

exec python server.py --host 0.0.0.0 --port 8765 >> /logs/drg-dip.log 2>&1
