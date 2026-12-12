#!/usr/bin/env bash
# Render runs this on every deploy (see render.yaml). It must be safe to run again and again.
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py createcachetable
python manage.py import_curriculum content/uganda-workbook-v1.json --publish --skip-existing
python manage.py sync_admins
