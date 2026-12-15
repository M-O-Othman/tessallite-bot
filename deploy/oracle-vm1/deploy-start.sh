#!/bin/sh
# Deploy container entry: the team's Docker daemon. Containers made for testing are
# disposable: at every start all containers, networks and volumes left in it are removed,
# and every 10 minutes containers stopped for more than 10 minutes are removed, with the
# networks and volumes nothing uses. Once a day (and at start) deploy-clean removes test
# containers running for more than a day, images no container uses and build cache over 2 GB.
(
    until docker info >/dev/null 2>&1; do sleep 1; done
    ids=$(docker ps -aq); [ -z "$ids" ] || docker rm -f $ids >/dev/null
    docker network prune -f >/dev/null; docker volume prune -af >/dev/null
    cleaned=0
    while :; do
        if [ $(( $(date -u +%s) - cleaned )) -ge 86400 ]; then
            /opt/elkabeer/deploy-clean
            cleaned=$(date -u +%s)
        fi
        sleep 600
        docker container prune -f --filter until=10m >/dev/null
        docker network prune -f --filter until=10m >/dev/null
        docker volume prune -af >/dev/null
    done
) &
exec dockerd-entrypoint.sh
