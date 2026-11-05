# Human portal and disposable application pilot

This Compose project adds no reverse proxy and never mounts the Docker socket.
It binds only to the configured host address. Use the device LAN address for a
private pilot or 127.0.0.1 for local-only testing.

Create runtime/portal.env outside Git with PORTAL_USER and the SHA-256 of the
Basic Auth password as PORTAL_PASSWORD_SHA256. Set BIND_ADDRESS in runtime/.env.
The portal is navigation only; linked administrative services retain separate
authentication.

The sample application is explicitly disposable and independent of factory
processes. Its data lives in runtime/sample-data. Back it up before upgrades.

Lifecycle:
- start: docker compose --env-file runtime/.env up -d
- health: curl /health on ports 8098 and 8099
- rollback: set APP_VERSION to the previous value and recreate sample-app
- stop: docker compose --env-file runtime/.env stop
- remove containers only: docker compose --env-file runtime/.env down
Never add -v; runtime/sample-data is the recovery fixture.

## Recommended production mode

Install the two user systemd units and keep both listeners on loopback. Humans
reach the portal through an authenticated SSH local forward, for example ports
8098/8099. The units enforce memory, swap, CPU and task caps. Runtime data and
portal credentials live outside Git at /opt/aipc/human-portal/runtime. Portal links derive their host from the browser request, so localhost SSH forwarding works; forward each linked port that the operator intends to use.
