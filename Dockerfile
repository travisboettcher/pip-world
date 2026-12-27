# The digest pins the exact base; Dependabot proposes a newer one weekly (.github/dependabot.yml)
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ARG VERSION=dev
ARG REVISION=
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_VERSION=$VERSION PIP_REVISION=$REVISION
WORKDIR /srv
COPY requirements.lock .
# Debian's security fixes too: the base image lags them by weeks, and CI's image scan fails on a fixable HIGH or CRITICAL
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
# requirements.lock is requirements.txt with every package pinned and hashed (README: "Dependencies")
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
# The base image leaves out the standard library's compiled files, and nothing may write them later: without this every module hook, a fresh
# interpreter (app/sandbox.py), compiled what it imports again (157 ms of CPU for an empty hook, against 36)
RUN python -m compileall -q -x 'site-packages|/test/|/idlelib/|/lib2to3/' "$(python -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')"
COPY app ./app
COPY web ./web
COPY worlds ./worlds
RUN useradd -u 10001 -m agent && mkdir /data && chown agent /data && mkdir -p /run/pip-runner && chmod 1777 /run/pip-runner
USER agent
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --start-interval=2s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
