web: python -m database.init_db && python -m database.load_data && gunicorn run:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120
