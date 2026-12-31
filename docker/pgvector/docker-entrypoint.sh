#!/bin/bash
set -e

PG_MAJOR=16
postgres_args=()

if [ "${PG_BIGM}" = "true" ]; then
  # install pg_bigm
  apt-get update
  apt-get install -y curl make gcc postgresql-server-dev-${PG_MAJOR}

  curl -LO https://github.com/pgbigm/pg_bigm/archive/refs/tags/v${PG_BIGM_VERSION}.tar.gz
  tar xf v${PG_BIGM_VERSION}.tar.gz
  cd pg_bigm-${PG_BIGM_VERSION}
  make USE_PGXS=1 PG_CONFIG=/usr/bin/pg_config
  make USE_PGXS=1 PG_CONFIG=/usr/bin/pg_config install

  cd -
  rm -rf v${PG_BIGM_VERSION}.tar.gz pg_bigm-${PG_BIGM_VERSION}

  # enable pg_bigm without touching postgresql.conf before initdb creates it
  postgres_args+=(-c shared_preload_libraries=pg_bigm)
fi

# Run the original entrypoint script
exec /usr/local/bin/docker-entrypoint.sh postgres "${postgres_args[@]}"
