# One image for everything: the API, the load generator and the offline evals.
FROM python:3.12-slim

# Don't write .pyc files, print logs immediately, keep the image small.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# Copy requirements first: Docker caches this layer, so code edits
# don't trigger a slow re-install of every dependency.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY console ./console
COPY loadgen ./loadgen
COPY evals ./evals
COPY prompts ./prompts
COPY data ./data

# Never run as root inside a container.
RUN useradd --create-home --uid 10001 bot
USER 10001

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
