#!/bin/bash
set -e
cd /home/aurimas/autotrading
set -a
source /home/aurimas/autotrading/.env
set +a
cd /home/aurimas/autotrading/current
exec .venv/bin/python dashboard.py
