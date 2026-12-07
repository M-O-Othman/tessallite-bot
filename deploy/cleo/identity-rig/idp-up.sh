#!/usr/bin/env bash
# idp-up.sh: the provider half of the identity rig, run as tessbot on cleo by up.sh.
#
#   idp-up.sh ad-env   make secrets/credentials.env when missing; print what ad-up.sh needs
#                      (for a pipe straight into ad-up.sh, never to a terminal or a file)
#   idp-up.sh up       read the keytab (base64) from ad-up.sh on stdin, start Keycloak and bring
#                      its realm to the expected state; safe to run again
#
# Writes, in secrets/ (mode 700, never committed, never printed):
#   credentials.env        every rig password and the OIDC client secret
#   tessallite-sso.env     the LDAP_*, PUBLIC_BASE_URL and WEBHOOK_ALLOW_HTTP settings for a test stack
#   tenant-sso-config.json the tenant's OIDC and SAML settings (PUT /api/v1/auth/sso-config)
#   saml-idp-metadata.xml  Keycloak's SAML descriptor (also inside tenant-sso-config.json)
#   http.keytab            Kerberos keytab for HTTP/gw.tessallite.local (XMLA Windows sign-in)
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
export DOCKER_HOST="${DOCKER_HOST:-unix:///run/user/$(id -u)/docker.sock}"
SECRETS="$here/secrets"
CREDS="$SECRETS/credentials.env"
CLEO_IP="${CLEO_IP:-192.168.1.188}"   # where ad-up.sh publishes the domain controller
BASE_DN="DC=tessallite,DC=local"
USERS_DN="CN=Users,$BASE_DN"
REALM=tessallite
ISSUER="http://tessallite-idp:8080/realms/$REALM"   # OIDC: Core fetches it inside Docker
# SAML: the browser-side addresses must have a dot or be localhost (python3-saml rejects
# single-label hosts, Bug-15776), so SAML uses localhost: Keycloak on its own published port, and
# the stack at the address a loop job's runner reaches it (test-slot maps deploy to 127.0.0.1)
KC_SAML_PORT="${KC_SAML_PORT:-18080}"
SAML_HOST="localhost:$KC_SAML_PORT"
# the test stack's public address and the SAML SP entity id Tessallite derives from it
# (PUBLIC_BASE_URL + /api/v1/auth/saml/metadata)
STACK_URL="${STACK_URL:-http://localhost:3000}"
SP_ENTITY_ID="$STACK_URL/api/v1/auth/saml/metadata"

umask 077
mkdir -p "$SECRETS"
pw() { printf 'Tess-%s-9a' "$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)"; }
if [ ! -s "$CREDS" ]; then
  {
    echo "AD_ADMIN_PASSWORD=$(pw)"
    echo "LDAP_BIND_PASSWORD=$(pw)"
    echo "XMLA_SVC_PASSWORD=$(pw)"
    echo "TEST_USER_PASSWORD=$(pw)"
    echo "KC_ADMIN_PASSWORD=$(pw)"
    echo "OIDC_CLIENT_SECRET=$(pw)"
  } > "$CREDS"
fi
set -a; . "$CREDS"; set +a

case "${1:-}" in
  ad-env)
    [ ! -t 1 ] || { echo "idp-up.sh: ad-env prints secrets; pipe it into ad-up.sh" >&2; exit 2; }
    echo "CLEO_IP=$CLEO_IP"; grep -E '^(AD_ADMIN|LDAP_BIND|XMLA_SVC|TEST_USER)_PASSWORD=' "$CREDS"
    exit 0 ;;
  up) ;;
  *) echo "usage: idp-up.sh ad-env | up" >&2; exit 2 ;;
esac

keytab="$(cat)"
[ -n "$keytab" ] || { echo "idp-up.sh: no keytab on stdin (did ad-up.sh fail?)" >&2; exit 1; }
printf '%s' "$keytab" | base64 -d > "$SECRETS/http.keytab"

CLEO_IP="$CLEO_IP" KC_SAML_PORT="$KC_SAML_PORT" docker compose --env-file "$CREDS" up -d --wait

# ---- Keycloak realm: LDAP federation, OIDC client, SAML client ---------------------------------
kc() { docker exec tessallite-idp /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
kcv() { kc "$@" --format csv --noquotes 2>/dev/null | head -1; }   # first value of a query
kc config credentials --server http://127.0.0.1:8080 --realm master --user admin \
  --password "$KC_ADMIN_PASSWORD" >/dev/null
kc get "realms/$REALM" >/dev/null 2>&1 || kc create realms -s realm="$REALM" -s enabled=true
# the rig's network is a public range (see compose.yml), which Keycloak's default "external"
# HTTPS requirement treats as outside callers; the rig serves plain HTTP inside Docker
kc update "realms/$REALM" -s sslRequired=NONE
realm_id="$(kcv get "realms/$REALM" --fields id)"

ldap_id="$(kcv get components -r "$REALM" -q name=samba-ad --fields id)"
if [ -z "$ldap_id" ]; then
  kc create components -r "$REALM" -s name=samba-ad -s providerId=ldap \
    -s providerType=org.keycloak.storage.UserStorageProvider -s parentId="$realm_id" \
    -s 'config.vendor=["ad"]' -s 'config.enabled=["true"]' \
    -s 'config.connectionUrl=["ldap://tessallite-ad-dc:389"]' -s 'config.authType=["simple"]' \
    -s "config.bindDn=[\"CN=svc-ldap,$USERS_DN\"]" -s "config.bindCredential=[\"$LDAP_BIND_PASSWORD\"]" \
    -s "config.usersDn=[\"$USERS_DN\"]" -s 'config.searchScope=["1"]' \
    -s 'config.usernameLDAPAttribute=["sAMAccountName"]' -s 'config.rdnLDAPAttribute=["cn"]' \
    -s 'config.uuidLDAPAttribute=["objectGUID"]' \
    -s 'config.userObjectClasses=["person, organizationalPerson, user"]' \
    -s 'config.editMode=["READ_ONLY"]' -s 'config.importEnabled=["true"]' \
    -s 'config.syncRegistrations=["false"]' -s 'config.trustEmail=["true"]' \
    -s 'config.connectionTimeout=["5000"]' -s 'config.readTimeout=["10000"]' >/dev/null
  ldap_id="$(kcv get components -r "$REALM" -q name=samba-ad --fields id)"
fi
kc update "components/$ldap_id" -r "$REALM" -s 'config.connectionTimeout=["5000"]' -s 'config.readTimeout=["10000"]'
mapper() {   # mapper NAME PROVIDER key=value...
  local name="$1" provider="$2"; shift 2
  [ -z "$(kcv get components -r "$REALM" -q name="$name" -q parent="$ldap_id" --fields id)" ] || return 0
  local args=() kv
  for kv in "$@"; do args+=(-s "config.\"${kv%%=*}\"=[\"${kv#*=}\"]"); done
  kc create components -r "$REALM" -s name="$name" -s providerId="$provider" \
    -s providerType=org.keycloak.storage.ldap.mappers.LDAPStorageMapper -s parentId="$ldap_id" \
    "${args[@]}" >/dev/null
}
mapper ad-groups group-ldap-mapper "groups.dn=$USERS_DN" group.name.ldap.attribute=cn \
  group.object.classes=group membership.ldap.attribute=member membership.attribute.type=DN \
  membership.user.ldap.attribute=sAMAccountName "groups.ldap.filter=(cn=tessallite-*)" mode=READ_ONLY \
  user.roles.retrieve.strategy=LOAD_GROUPS_BY_MEMBER_ATTRIBUTE preserve.group.inheritance=false \
  ignore.missing.groups=false drop.non.existing.groups.during.sync=false
mapper display-name user-attribute-ldap-mapper ldap.attribute=displayName user.model.attribute=displayName \
  read.only=true always.read.value.from.ldap=true is.mandatory.in.ldap=false
groups_mapper_id="$(kcv get components -r "$REALM" -q name=ad-groups -q parent="$ldap_id" --fields id)"
# Sign-in reads the directory live; the sync only pre-loads users and groups.  It fails when the
# tessbot firewall does not yet allow cleo's directory ports (deploy/cleo/setup-cleo.sh).
if ! { kc create "user-storage/$ldap_id/sync?action=triggerFullSync" -r "$REALM" >/dev/null &&
       kc create "user-storage/$ldap_id/mappers/$groups_mapper_id/sync?direction=fedToKeycloak" -r "$REALM" >/dev/null; }; then
  echo "idp-up.sh: WARNING: Keycloak cannot reach the directory at $CLEO_IP:389; sign-in will fail until the tessbot firewall allows it" >&2
fi

client() {   # client CLIENT_ID: prints its internal id
  kcv get clients -r "$REALM" -q clientId="$1" --fields id
}
protocol_mapper() {   # protocol_mapper CLIENT_UUID NAME PROTOCOL MAPPER key=value...
  local cid="$1" name="$2" protocol="$3" provider="$4"; shift 4
  kc get "clients/$cid/protocol-mappers/models" -r "$REALM" --fields name --format csv --noquotes \
    | grep -qx "$name" && return 0
  local args=() kv
  for kv in "$@"; do args+=(-s "config.\"${kv%%=*}\"=\"${kv#*=}\""); done
  kc create "clients/$cid/protocol-mappers/models" -r "$REALM" -s name="$name" -s protocol="$protocol" \
    -s protocolMapper="$provider" "${args[@]}" >/dev/null
}

oidc_id="$(client tessallite)"
if [ -z "$oidc_id" ]; then
  kc create clients -r "$REALM" -s clientId=tessallite -s enabled=true -s publicClient=false \
    -s secret="$OIDC_CLIENT_SECRET" -s 'redirectUris=["*"]' -s standardFlowEnabled=true \
    -s directAccessGrantsEnabled=true >/dev/null
  oidc_id="$(client tessallite)"
fi
protocol_mapper "$oidc_id" groups openid-connect oidc-group-membership-mapper claim.name=groups \
  full.path=false id.token.claim=true access.token.claim=true userinfo.token.claim=true

saml_id="$(client "$SP_ENTITY_ID")"
if [ -z "$saml_id" ]; then
  kc create clients -r "$REALM" -s clientId="$SP_ENTITY_ID" -s protocol=saml -s enabled=true \
    -s 'redirectUris=["*"]' -s 'attributes."saml.assertion.signature"="true"' \
    -s 'attributes."saml.server.signature"="true"' -s 'attributes."saml.client.signature"="false"' \
    -s 'attributes."saml.force.name.id.format"="true"' -s 'attributes."saml_name_id_format"="email"' >/dev/null
  saml_id="$(client "$SP_ENTITY_ID")"
fi
protocol_mapper "$saml_id" email saml saml-user-property-mapper user.attribute=email \
  attribute.name=email attribute.nameformat=Basic
protocol_mapper "$saml_id" displayName saml saml-user-attribute-mapper user.attribute=displayName \
  attribute.name=displayName attribute.nameformat=Basic
protocol_mapper "$saml_id" groups saml saml-group-membership-mapper attribute.name=groups \
  attribute.nameformat=Basic full.path=false single=true

# ---- settings for a Tessallite test stack ------------------------------------------------------
docker exec tessallite-idp bash -c "exec 3<>/dev/tcp/127.0.0.1/8080 && printf 'GET /realms/$REALM/protocol/saml/descriptor HTTP/1.0\r\nHost: $SAML_HOST\r\n\r\n' >&3 && cat <&3" \
  | tr -d '\r' | sed '1,/^$/d' > "$SECRETS/saml-idp-metadata.xml"
grep -q 'EntityDescriptor' "$SECRETS/saml-idp-metadata.xml" || { echo "up.sh: SAML descriptor not served" >&2; exit 1; }
{
  echo "# Tessallite stack settings for the identity rig on cleo (generated by up.sh; test values only)."
  echo "AUTH_BACKENDS=local,ldap"
  echo "LDAP_ENABLED=true"
  echo "LDAP_URL=ldaps://cleo.mynet:636"
  echo "LDAP_USE_SSL=true"
  echo "LDAP_BIND_DN=CN=svc-ldap,$USERS_DN"
  echo "LDAP_BIND_PASSWORD=$LDAP_BIND_PASSWORD"
  echo "LDAP_USER_SEARCH_BASE=$USERS_DN"
  echo "LDAP_GROUP_SEARCH_BASE=$USERS_DN"
  echo "PUBLIC_BASE_URL=$STACK_URL"
  echo "WEBHOOK_ALLOW_HTTP=true"
} > "$SECRETS/tessallite-sso.env"
# the tenant's OIDC and SAML settings: body of PUT /api/v1/auth/sso-config (tenant admin)
python3 - "$SECRETS/saml-idp-metadata.xml" "$ISSUER" "$OIDC_CLIENT_SECRET" > "$SECRETS/tenant-sso-config.json" <<'PY'
import json, sys
xml, issuer, secret = open(sys.argv[1]).read().strip(), sys.argv[2], sys.argv[3]
print(json.dumps({
    "oidc": {"issuer": issuer, "client_id": "tessallite", "client_secret": secret,
             "scopes": "openid email profile", "groups_claim": "groups"},
    "saml": {"idp_metadata_xml": xml},
}, indent=2))
PY

echo "provider up: tessallite-idp (11.0.8.20) on network tessallite_identity, SAML at http://$SAML_HOST; settings in $SECRETS"
