# Backup runner: rayhr-backup with pg_dump/pg_restore from the same PostgreSQL major
# version as the database (16), age for encryption and jq for manifests.
#   docker compose --profile backup up -d backup
#   docker compose run --rm backup create|verify|restore|list|prune
# Match the database's major version; override to use a registry mirror.
ARG POSTGRES_IMAGE=postgres:16-bookworm
FROM ${POSTGRES_IMAGE}
RUN apt-get update \
 && apt-get install -y --no-install-recommends age jq \
 && rm -rf /var/lib/apt/lists/*
COPY infrastructure/backup/rayhr-backup /usr/local/bin/rayhr-backup
RUN useradd --system --uid 1001 --create-home rayhr \
 && mkdir -p /backups && chown rayhr /backups
USER rayhr
VOLUME ["/backups"]
ENTRYPOINT ["rayhr-backup"]
CMD ["schedule"]
