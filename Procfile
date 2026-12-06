web: gunicorn --workers 2 --bind 0.0.0.0:$PORT wsgi:application
worker: flask --app run.py run-email-worker
