# PostgreSQL 16 + pgvector + pg_bigm (Japanese n-gram index for keyword search)
FROM pgvector/pgvector:pg16
ARG PG_BIGM_VERSION=v1.2-20261118
# PG_CONFIG: the image has no pg_config on PATH, so point make at the server's one.
# with_llvm=no: skip JIT bitcode, which would need a matching clang.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential postgresql-server-dev-16 libicu-dev git ca-certificates \
 && git clone --depth 1 --branch "${PG_BIGM_VERSION}" https://github.com/pgbigm/pg_bigm.git /tmp/pg_bigm \
 && make -C /tmp/pg_bigm USE_PGXS=1 PG_CONFIG=/usr/lib/postgresql/16/bin/pg_config with_llvm=no \
 && make -C /tmp/pg_bigm USE_PGXS=1 PG_CONFIG=/usr/lib/postgresql/16/bin/pg_config with_llvm=no install \
 && apt-get purge -y build-essential postgresql-server-dev-16 libicu-dev git \
 && apt-get autoremove -y && rm -rf /var/lib/apt/lists/* /tmp/pg_bigm