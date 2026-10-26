#!/bin/sh
# Deploy container entry: the team's Docker daemon. Containers made for testing are
# disposable: at every start all containers, networks and volumes left in it are removed,
# and every 10 minutes containers stopped for more than 10 minutes are removed, with the
# networks and volumes nothing uses. Only the image cache is kept.
(
    until docker info >/dev/null 2>&1; do sleep 1; done
    ids=$(docker ps -aq); [ -z "$ids" ] || docker rm -f $ids >/dev/null
    docker network prune -f >/dev/null; docker volume prune -af >/dev/null
    while :; do
        sleep 600
        docker container prune -f --filter until=10m >/dev/null
        docker network prune -f --filter until=10m >/dev/null
        docker volume prune -af >/dev/null
    done
) &
exec dockerd-entrypoint.sh
