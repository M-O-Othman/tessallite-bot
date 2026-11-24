#!/usr/bin/env bash
# up.sh: start or refresh the identity test rig on cleo.  Run from a machine that can sign in to
# cleo as both oz (the domain controller in oz's Docker) and tessbot (Keycloak in the Bots'
# rootless Docker), for example the dev PC:
#
#   bash deploy/cleo/identity-rig/up.sh
#
# It copies the rig files to /work/tessbot/identity-rig, then pipes the directory passwords from
# tessbot's secrets into ad-up.sh and the keytab back into idp-up.sh.  The secrets pass only
# through the pipe: they are never written here, printed or put on a command line.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
OZ="${CLEO_OZ:-cleo}"                      # ssh target for oz on cleo
BOT="${CLEO_TESSBOT:-tessbot@cleo.mynet}"  # ssh target for tessbot on cleo
DIR=/work/tessbot/identity-rig

ssh "$BOT" "mkdir -p $DIR && chmod 755 $DIR"
scp -q "$here"/{compose.yml,compose-ad.yml,ad-up.sh,idp-up.sh,directory.txt,.gitignore} "$BOT:$DIR/"
ssh "$BOT" "bash $DIR/idp-up.sh ad-env" \
  | ssh "$OZ" "bash $DIR/ad-up.sh" \
  | ssh "$BOT" "bash $DIR/idp-up.sh up"

# The Bots and test-stack read the settings on VM 1 as /shared/identity-rig (root, 0600).
# VM1_SSH holds the ssh arguments for opc on VM 1, for example "-i ~/.ssh/<key> opc@<address>".
if [ -z "${VM1_SSH:-}" ]; then
  echo "up.sh: VM1_SSH is not set; the settings were not copied to VM 1's /shared/identity-rig" >&2
  exit 0
fi
# shellcheck disable=SC2086  # VM1_SSH is a list of ssh arguments
ssh "$BOT" "tar -C $DIR/secrets -cf - tessallite-sso.env tenant-sso-config.json saml-idp-metadata.xml http.keytab credentials.env" \
  | ssh $VM1_SSH 'sudo -n install -d -m 700 /srv/agents-shared/identity-rig &&
      sudo -n tar -C /srv/agents-shared/identity-rig --no-same-owner -xf - &&
      sudo -n sh -c "chmod 600 /srv/agents-shared/identity-rig/*"'
echo "settings copied to VM 1: /shared/identity-rig"
