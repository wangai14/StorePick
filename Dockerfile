FROM python:3.11-slim-bookworm
WORKDIR /app
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
ARG WITH_BROWSER=0
COPY requirements.txt requirements-browser.txt ./
RUN pip install --no-cache-dir -r requirements.txt && \
    if [ "$WITH_BROWSER" = "1" ]; then pip install --no-cache-dir -r requirements-browser.txt && \
    python -m playwright install --with-deps --only-shell chromium && chmod -R a+rX /opt/browsers; fi
COPY app.py engine.py quality.py collector.py platforms.py shopcsv.py operations.py dynamic.py index.html ./
ENV BIND=0.0.0.0 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8731
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD ["python","-c","import urllib.request;urllib.request.urlopen('http://127.0.0.1:8731/healthz',timeout=4)"]
CMD ["python","app.py"]
