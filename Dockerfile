FROM ubuntu:22.04

RUN apt-get update && apt-get install -y tini && rm -rf /var/lib/apt/lists/*
ENTRYPOINT ["tini", "--"]

RUN apt-get update && apt-get install -y python3-pip python3-venv && rm -rf /var/lib/apt/lists/*
RUN pip3 install "poetry>=1.4,<1.5"

RUN python3 -m venv /opt/venv
ENV VIRTUAL_ENV=/opt/venv
ENV PATH=/opt/venv/bin:$PATH

WORKDIR /src

COPY pyproject.toml poetry.lock /src/
RUN poetry install --no-root

COPY app.py /src/

RUN useradd -m -r -p! gnss
USER gnss
ENV PYTHONUNBUFFERED=1
CMD ["gunicorn", "app:app", "--enable-stdio-inheritance", "--access-logfile=-", "--bind=0.0.0.0:8000"]
