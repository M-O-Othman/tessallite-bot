# Identity test rig on cleo

A directory and an identity provider for the Bots' sign-in tests (owner, 24 Nov 2026): LDAP,
LDAPS and Kerberos from a Samba 4 Active Directory domain controller, and OIDC and SAML from
Keycloak, whose users and groups come from that directory.  It replaces the dev-PC-only rig in
the workspace's `docs/guides/guides_ldap-ad-sso-test-rig.md` for loop work.

## What runs where

| Container | Docker | Address | Serves |
|---|---|---|---|
| `tessallite-ad-dc` (`nowsci/samba-domain`, pinned) | oz's Docker on cleo | `cleo.mynet` (192.168.1.188): 88 tcp/udp, 389, 464, 636 | realm `TESSALLITE.LOCAL`, base DN `DC=tessallite,DC=local`, LDAP and LDAPS (self-signed), Kerberos KDC |
| `tessallite-idp` (Keycloak 26.0.7) | tessbot's rootless Docker | OIDC: `http://tessallite-idp:8080` on network `tessallite_identity` (11.0.8.20); SAML: `http://localhost:18080` (published on loopback, `KC_SAML_PORT`) | realm `tessallite`: OIDC client `tessallite` (code flow and password grant, `groups` claim), SAML client named after the stack's SP entity id (signed assertions; `email`, `displayName`, `groups`) |

Why two Dockers:
- Samba cannot provision in rootless Docker: its security-context switches panic under a user
  namespace.
- Keycloak must sit in the Bots' Docker. Tessallite fetches OIDC discovery and keys only from
  globally routable addresses (SSRF guard), so the stack's Core container joins the rig's
  11.0.8.0/24 network, which Docker routes internally (the webhook receiver fixture uses
  11.0.0.0/24-11.0.3.0/24 the same way).
- SAML uses `localhost` addresses: the SAML library (python3-saml) rejects single-label hosts
  such as `tessallite-idp` and `deploy`, so every SAML sign-in failed with HTTP 500 (Bug-15776).
  Keycloak is published on `127.0.0.1:18080`, a port of its own beside the stack's 3000 and 8080,
  and the stack's `PUBLIC_BASE_URL` is `http://localhost:3000`.  Keycloak has no fixed hostname,
  so it answers OIDC as `tessallite-idp:8080` and SAML as `localhost:18080`.
- Keycloak reaches the directory at cleo's address through the tessbot firewall rule for ports
  88, 389, 464 and 636 (`deploy/cleo/setup-cleo.sh`).

## Accounts

`directory.txt` lists the test users and their groups:
- `sso.user1` in `tessallite-users`;
- `sso.admin1` in `tessallite-users` and `tessallite-admins`;
- `sso.analyst1` in `tessallite-users` and `tessallite-analysts`;
- `sso.modeller1` in `tessallite-users` and `tessallite-modellers`;
- `sso.technical1` in `tessallite-users`, `tessallite-analysts` and `tessallite-technical`;
- `sso.nogroups1` in no group.

`oidc.*` and `saml.*` are the same six accounts with the same groups (`oidc.admin1`,
`saml.analyst1` and so on). An account signs in through one provider only: the first provider to
sign it in creates it, and Tessallite refuses that account from any other provider. So use
`sso.*` for LDAP, `oidc.*` for OIDC and `saml.*` for SAML, all in one test tenant.

The access each account gets, and the group mappings a new stack needs for it, are in the
workspace's `docs/architecture/rules-of-engagement.md`, "Identity test accounts".

Every user has the mail address `<user>@tessallite.local`.

Keycloak leaves the `groups` claim out (rather than sending `[]`) for a user in no group, such as
`sso.nogroups1`. Tessallite reads a missing claim as "the provider sent no group information" and
keeps the user's roles. So test a revocation over OIDC by removing one of several groups; removing
the last group only tests the keep-roles path.

Service accounts:
- `svc-ldap` is the bind account, for Tessallite and Keycloak;
- `svc-xmla` holds the service principal `HTTP/gw.tessallite.local`, for XMLA Windows sign-in.

All passwords are random test values made on the first run.

## Secrets

`/work/tessbot/identity-rig/secrets/` (tessbot only, mode 700) holds:

| File | Contents |
|---|---|
| `credentials.env` | every password and the OIDC client secret (`TEST_USER_PASSWORD` is the users' password) |
| `tessallite-sso.env` | the stack settings: `AUTH_BACKENDS=local,ldap`, `LDAP_*` (LDAPS to `cleo.mynet:636`), `PUBLIC_BASE_URL`, `WEBHOOK_ALLOW_HTTP=true` |
| `tenant-sso-config.json` | the tenant's OIDC and SAML settings, the body of `PUT /api/v1/auth/sso-config` (tenant admin) |
| `saml-idp-metadata.xml` | Keycloak's SAML descriptor |
| `http.keytab` | the keytab for `HTTP/gw.tessallite.local` |

The same files are copied to VM 1 as `/shared/identity-rig/`, where the Bots and `test-stack`
read them.  Never print them or put them in a tracked file.

## Use from a loop job

1. `TEST_STACK_IDENTITY=1 /shared/bin/test-stack up` from the tessallite checkout. The stack gets
   the rig's settings, and Core (`infra-core-1`) joins `tessallite_identity`.
2. For OIDC and SAML, as the demo tenant's admin, `PUT /api/v1/auth/sso-config` with
   `/shared/identity-rig/tenant-sso-config.json`.
3. Sign in:
   - LDAP: through the ordinary login with a test user's mail address and `TEST_USER_PASSWORD`.
   - OIDC or SAML: from a client container on the host network (`--network host`, as
     `test-slot` runs), with `--add-host tessallite-idp:11.0.8.20`. It reaches the stack at
     `http://localhost:3000` and SAML sign-in at `http://localhost:18080`.
   - For tokens without a browser, use the OIDC password grant at
     `http://tessallite-idp:8080/realms/tessallite/protocol/openid-connect/token`.
4. Change group membership (for revoke and elevation tests) over LDAPS as
   `CN=Administrator,CN=Users,DC=tessallite,DC=local` with `AD_ADMIN_PASSWORD`, for example with
   `ldap3` adding or deleting the user's DN in the group's `member` attribute.  `docker exec` from
   a job does not reach the directory: it runs in oz's Docker, not tessbot's.
5. Kerberos: use `http.keytab` with a `krb5.conf` naming `cleo.mynet` as the KDC for
   `TESSALLITE.LOCAL` and `dns_canonicalize_hostname = false` (workspace
   `docs/guides/guides_ldap-ad-sso-test-rig.md`, "Kerberos for XMLA Windows sign-in").

`test-stack down` removes the stack only; the rig stays up.

## Operations

- Start or refresh, from the dev PC (needs sign-in to cleo as oz and as tessbot, and to VM 1 as
  opc): `VM1_SSH="-i ~/.ssh/<VM 1 key> opc@<VM 1 address>" bash deploy/cleo/identity-rig/up.sh`.
  It is safe to run again: accounts, clients and secrets are kept, and the settings are copied
  to VM 1's `/shared/identity-rig` again.
- Firewall: Keycloak and the Bots' stacks reach the directory only once the tessbot firewall on
  cleo allows ports 88, 389, 464 and 636 on cleo's address (`deploy/cleo/setup-cleo.sh`).  Until
  then `up.sh` warns that Keycloak cannot reach the directory.  Install the updated rules, as the
  owner on cleo: `sudo bash ~/setup-cleo.sh` (whole setup again), or copy the rules alone:
  `sudo install -m 644 /tmp/tessbot-firewall.nft /etc/tessbot-firewall.nft && sudo nft -f /etc/tessbot-firewall.nft`.
- Status:
  - `ssh cleo 'docker ps --filter name=tessallite-ad-dc'`;
  - `ssh tessbot@cleo.mynet 'docker ps --filter name=tessallite-idp'`.
- Group membership:
  `ssh cleo 'docker exec tessallite-ad-dc samba-tool group addmembers tessallite-admins sso.user1'`
  (`removemembers` to take it away).
- Remove:
  - `ssh cleo 'docker compose -f /work/tessbot/identity-rig/compose-ad.yml down -v'`;
  - `ssh tessbot@cleo.mynet 'cd /work/tessbot/identity-rig && docker compose down -v'`.
