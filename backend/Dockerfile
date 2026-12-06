FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends gcc curl openssh-client && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
COPY backend/requirements-lgtm.txt ./requirements-lgtm.txt
RUN pip install --no-cache-dir -r requirements.txt -r requirements-lgtm.txt

COPY backend/app ./app
COPY infra/ansible ./infra/ansible

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
