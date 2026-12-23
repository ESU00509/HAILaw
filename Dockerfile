FROM python:3.13-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY notes/ notes/
COPY web/ web/
COPY evals/ evals/
RUN python -m unittest -q
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8000"]
