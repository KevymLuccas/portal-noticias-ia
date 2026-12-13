# Portal de Notícias IA — worker que roda o ciclo em laço.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=America/Sao_Paulo

# Fontes para as capas (Pillow) e rsync/ssh para a publicação opcional do site.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core rsync openssh-client tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[todos]"

# Pasta de trabalho: config.toml, .env, data/ e public/ ficam aqui (montados pelo compose).
RUN useradd --create-home --uid 1000 portal && mkdir -p /portal && chown portal:portal /portal
WORKDIR /portal
COPY --chown=portal:portal config.toml config.demo.toml ./
COPY --chown=portal:portal examples ./examples
USER portal

ENTRYPOINT ["portal-ia"]
CMD ["agendar", "--a-cada", "60"]
