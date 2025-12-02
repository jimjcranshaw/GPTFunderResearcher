FROM python:3.10-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY funder_research2.py .
COPY export_to_csv.py .
RUN mkdir /app/exports
RUN mkdir /app/temp_export

CMD ["python", "funder_research2.py"]
