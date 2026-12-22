FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
USER nobody
# Un seul processus : la file des messages est traitée dans l'application.
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8020"]
