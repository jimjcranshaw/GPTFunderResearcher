FROM python:3.9-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY update_supabase_status.py .

CMD ["python", "update_supabase_status.py"]
