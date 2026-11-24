#!/usr/bin/env bash
# ad-up.sh: the directory half of the identity rig, run as oz on cleo by up.sh.  Starts the Samba
# domain controller (compose-ad.yml) and brings its accounts, groups and service principal to the
# state in directory.txt.  Safe to run again.
#
# stdin:  KEY=VALUE lines from idp-up.sh ad-env (CLEO_IP and the directory passwords); never argv.
# stdout: the HTTP/gw.tessallite.local keytab, base64 (for idp-up.sh to keep); all else on stderr.
set -euo pipefail
exec 3>&1 1>&2

here="$(cd "$(dirname "$0")" && pwd)"
while IFS= read -r line; do
  [[ "$line" =~ ^(CLEO_IP|AD_ADMIN_PASSWORD|LDAP_BIND_PASSWORD|XMLA_SVC_PASSWORD|TEST_USER_PASSWORD)=(.*)$ ]] \
    && export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
done
: "${CLEO_IP:?}" "${AD_ADMIN_PASSWORD:?}" "${LDAP_BIND_PASSWORD:?}" "${XMLA_SVC_PASSWORD:?}" "${TEST_USER_PASSWORD:?}"

docker compose -f "$here/compose-ad.yml" up -d --wait

ad() { docker exec tessallite-ad-dc samba-tool "$@"; }
ad_user() {   # ad_user NAME PASSWORD [samba-tool create options]
  local name="$1" pass="$2"; shift 2
  ad user show "$name" >/dev/null 2>&1 || ad user create "$name" "$pass" "$@" >/dev/null
  ad user setpassword "$name" --newpassword="$pass" >/dev/null
  ad user setexpiry "$name" --noexpiry >/dev/null
}
ad user setpassword administrator --newpassword="$AD_ADMIN_PASSWORD" >/dev/null
ad_user svc-ldap "$LDAP_BIND_PASSWORD"
ad_user svc-xmla "$XMLA_SVC_PASSWORD"
ad spn list svc-xmla 2>/dev/null | grep -q 'HTTP/gw.tessallite.local' || ad spn add HTTP/gw.tessallite.local svc-xmla
while IFS='|' read -r user given surname groups; do
  user="$(echo "$user" | xargs)"; [ -n "$user" ] && [ "${user:0:1}" != "#" ] || continue
  given="$(echo "$given" | xargs)"; surname="$(echo "$surname" | xargs)"; groups="$(echo "$groups" | xargs)"
  ad_user "$user" "$TEST_USER_PASSWORD" --given-name="$given" --surname="$surname" \
    --mail-address="$user@tessallite.local"
  IFS=',' read -ra wanted <<< "$groups"
  for g in "${wanted[@]}"; do
    g="$(echo "$g" | xargs)"; [ -n "$g" ] || continue
    ad group show "$g" >/dev/null 2>&1 || ad group add "$g" >/dev/null
    ad group listmembers "$g" | grep -qx "$user" || ad group addmembers "$g" "$user" >/dev/null
  done
done < "$here/directory.txt"

docker exec tessallite-ad-dc bash -c 'rm -f /tmp/http.keytab && samba-tool domain exportkeytab /tmp/http.keytab --principal=HTTP/gw.tessallite.local >/dev/null && base64 -w0 /tmp/http.keytab && rm -f /tmp/http.keytab' >&3
echo "directory up: tessallite-ad-dc on $CLEO_IP (LDAP 389, LDAPS 636, Kerberos 88)"
