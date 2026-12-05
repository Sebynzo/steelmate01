FROM python:3.12-slim
WORKDIR /opt/steelmate
RUN groupadd --system steelmate && useradd --system --gid steelmate steelmate && mkdir /data && chown steelmate:steelmate /data
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
USER steelmate
ENV PYTHONUNBUFFERED=1 STEELMATE_DB=/data/steelmate.sqlite3
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/catalog',timeout=3).close()"
CMD ["python","-m","app.server","--host","0.0.0.0","--port","8000"]
