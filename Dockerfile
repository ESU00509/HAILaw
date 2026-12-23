FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY notes/ notes/
COPY web/ web/
COPY evals/ evals/
RUN python -m unittest -q
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8000"]
