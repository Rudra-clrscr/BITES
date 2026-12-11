# Bite summarizer API, CPU-only Linux server. Built by deploy/docker-compose.yml from the REPO
# ROOT (it needs deploy/gunicorn.conf.py); by hand:
#   docker build -f bite_service/Dockerfile -t bonc-bite .
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app/bite_service

COPY bite_service/requirements.txt ./
RUN pip install -r requirements.txt "gunicorn>=23"

RUN useradd --create-home --uid 1000 app
COPY deploy/gunicorn.conf.py /app/deploy/gunicorn.conf.py
COPY bite_service/wsgi.py ./
COPY bite_service/config ./config
COPY bite_service/app ./app

USER app
EXPOSE 8090
# Exactly one worker: the job queue lives in the process (gunicorn.conf.py refuses more).
CMD ["gunicorn", "-c", "/app/deploy/gunicorn.conf.py", "wsgi:app"]
