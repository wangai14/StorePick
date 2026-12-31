FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py engine.py quality.py collector.py platforms.py shopcsv.py index.html ./
ENV BIND=0.0.0.0
EXPOSE 8731
CMD ["python","app.py"]
