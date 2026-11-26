# Network and administrative process boundary

The installed HTTP service (`selfhost-nas.service`) runs as the dedicated `nas-web` system account, without Linux capabilities, private environment/session secrets, Docker membership or permission to modify application code. Its systemd sandbox hides configured NAS/configuration locations and raw devices. It serves public static files and forwards bounded API envelopes through a local Unix socket.

`selfhost-nas-core.service` owns the administrative application and its private configuration. It has no TCP HTTP listener. The control socket's root-owned parent is not writable by its clients; Linux kernel peer credentials must identify the dedicated gateway UID. Request framing, body/header limits, registered API routes/methods, typed input models, authentication, owner roles and CSRF/origin checks are validated inside the privileged boundary. There is no generic shell, command-name, module-import or arbitrary-file RPC operation. Downloads use bounded response frames.

Native first-run testing found that the worker's effective capability set lacked `CAP_SETUID`, so an OS identity probe failed even when the target user's folder permissions were correct. The root worker explicitly retains `CAP_SETUID`, `CAP_SETGID` and `CAP_FSETID` for those fixed helpers. File-access probes use `setpriv` with the resolved account IDs, initialized groups and no-new-privileges, without opening a login/PAM session. This applies only to the local administrative worker; the gateway has zero effective capabilities. Native checks verify both sets.

The worker remains a substantial root application: filesystem management, Docker/systemd operations, metadata recovery, backup and notification code still execute there. This is isolation of the network listener and its secrets, not proof of a minimal privileged helper or complete containment of every authenticated backend bug. A compromised gateway could capture credentials/session cookies passing through it and act within their authority. Further reduction of the trusted administrative code and broader adversarial testing remain worthwhile.

Caddy also runs without root. Its administration interface uses a Unix socket under a private runtime directory, rather than an unauthenticated localhost TCP listener accessible to other local users. The gateway cannot access that socket. Known default admin policies are migrated while custom site rules are preserved; unfamiliar admin policies/compact global configurations require manual review. Reloads explicitly address the protected socket. The retained Docker proxy compatibility definition uses the same private socket inside its own temporary runtime directory.

The independent installer/storage recovery helpers and data startup guards remain outside this HTTP process. Installation snapshots/stops/restores the core worker unit together with the gateway, so a rollback does not leave administrative code running from a replaced directory. Recovery ordering preserves management availability when data disks or operation reviews block Docker/Samba.

## Observed checks

- Linux protocol tests cover real Unix sockets/peer UIDs, authentication/CSRF, duplicate/unsupported headers, path/method limits, oversized frames, worker unavailability and static fallback.
- The owned Ubuntu VM verified actual non-root gateway/root worker UIDs, no TCP listener owned by the administrative worker, denied private config/session-key/code-write/device/Docker/admin-socket access from the gateway sandbox, and rejection of the wrong kernel peer UID.
- Native installation, browser login/navigation, graceful failed-upgrade rollback, a storage-configuration hard VM power cut and missing-live-disk browser access passed with this boundary.

The mechanism follows the [Python Unix stream APIs](https://docs.python.org/3.12/library/asyncio-stream.html), [systemd execution sandbox](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) and [Caddy admin/reload interfaces](https://caddyserver.com/docs/caddyfile/options#admin). These references describe mechanisms; the project-specific evidence is in the disposable lab report.

Operation-history chronology now uses append order rather than wall-clock timestamps. Six regression cases reproduced a hidden-newer-backup-failure defect before the fix and passed afterwards. System timestamps remain display information; the change does not modify the clock or migrate the journal schema. See [clock regression evidence](validation/operation-clock.json).
