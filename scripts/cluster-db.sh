#!/bin/sh
set -eu
umask 077
mkdir -p .state
if [ ! -e .state/cluster.env ]; then
  printf 'POSTGRES_PASSWORD=%s\n' "$(python3 -c 'import secrets;print(secrets.token_hex(24))')" >.state/cluster.env
fi
if docker container inspect ayllu-postgres >/dev/null 2>&1; then
  docker start ayllu-postgres >/dev/null
else
  docker run -d --name ayllu-postgres --env-file .state/cluster.env -e POSTGRES_DB=ayllu \
    -p 127.0.0.1:15439:5432 -v ayllu-postgres:/var/lib/postgresql/data postgres:16-alpine
fi
for i in $(seq 1 60); do
  if docker exec ayllu-postgres pg_isready -h 127.0.0.1 -U postgres -d ayllu >/dev/null; then exit 0; fi
  sleep 1
done
exit 1
