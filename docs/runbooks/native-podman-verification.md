# Native rootless Podman verification

Docker Compose is the default verification engine and the engine used by CI. On a host
that has rootless Podman instead, both verifiers can run natively:

```bash
VERIFY_RUNTIME=podman ./scripts/verify
VERIFY_RUNTIME=podman ./scripts/verify --pr BASE_SHA MERGE_SHA
VERIFY_RUNTIME=podman ./scripts/verify-oca-document-page
```

`VERIFY_RUNTIME` unset or `docker` selects Docker Compose. `podman` selects native
rootless Podman for the whole run: image build, database, every Odoo run, inspection and
teardown. Any other value, including an empty one, exits with status 2 before selection,
tests or containers. Podman mode also exits with status 2, before it contacts any
service or touches project state, unless the CLI is the local rootless engine:
`CONTAINER_HOST` and `CONTAINER_CONNECTION` must be unset, `podman --version` must
report the native CLI, `podman unshare true` must succeed and `podman info` must report
rootless, non-remote operation. A remote client, including one made remote by
`engine.remote` in `containers.conf` or podman-remote, rejects `podman unshare` without
connecting; a rootful engine rejects it too. It uses no `podman-compose`, socket or
Docker API shim.

Both verifiers, with either engine, also exit with status 2 before they touch project
state unless their teardown can run: util-linux `setsid` must support `--wait`, GNU
coreutils `timeout` must support `--kill-after`, and `VERIFY_TEARDOWN_SECONDS`
(default 300) must be a whole number of seconds from 1 to 999999999. They check this by
running the teardown mechanism once, as `setsid -w timeout -k 10 <seconds> true`.

## What stays the same

Both engines share one set of phases in `scripts/verify` and
`scripts/verify-oca-document-page`; only `scripts/lib/runtime.sh` knows how to call each
engine. With either engine, `scripts/verify` accepts the same selection (`--pr`,
`--addons`, full and documentation-only) and runs the same four parts, or only the one
named in `VERIFY_PART`. Together the parts cover the five prior-source populated
upgrades, uninstall and reinstall, standalone and combined suites, native Project
sharing and browser tests, and lifecycle and concurrency or crash probes. Focused runs
skip the standalone installations that the selection does not affect; see
[the contributor checks](../contributing.md). The OCA Document Page install, upgrade,
uninstall and reinstall checks also run the same way with either engine. The OCA fixture
still pins OCA `knowledge` at `e4a12c0c99866a5850840941d6f7ae3b3b27280d`.

The Podman settings mirror `compose.yaml` with `compose.verify.yaml` and
`compose.oca-document-page.yaml`. `scripts/tests/test_runtime.py` compares them with the
resolved Compose configuration wherever Docker Compose is installed, including CI:

- each run owns a fresh project, named from the checkout, the start time in nanoseconds
  and the process ID, so a delayed teardown can never target a later run; its network,
  named volumes and containers carry the label
  `odoo-agile-delivery.verify.project=<project>`;
- the network is internal: the database is reachable as `db`, there is no external route
  and no Odoo run publishes a host port;
- `./scripts/verify` runs Odoo with a read-only root filesystem, a `/tmp` tmpfs and
  private named volumes for the filestore and database; the OCA fixture keeps its
  Compose layout with a tmpfs database;
- Odoo runs as the image's non-root user and every input is mounted read-only;
- the image is built from the same Dockerfile, tagged per checkout as
  `localhost/odoo-agile-delivery-verify:<checkout hash>` or
  `localhost/odoo-agile-oca-document-page-fixture:<checkout hash>`, and every run uses
  the built image ID, so a rebuild cannot change the image mid-run. The Dockerfile's
  Docker Hub base is passed fully qualified (for example `docker.io/library/odoo:19.0`),
  so the build does not depend on host short-name configuration.

Rootless Podman runs healthchecks through systemd timers, which the verifier does not
assume. It instead waits for the database with the Compose healthcheck command plus a
real TCP query through the internal `db` alias, within `VERIFY_DB_READY_SECONDS`
(default 180), measured in whole seconds. Each check is bounded by the time left, and a
check that succeeds at or after the deadline counts as a timeout. A stopped database or
an expired deadline fails the run. The database's last log lines are shown only if the
engine returns them within 5 seconds, so stalled logs cannot hold up teardown.

## Database password

Docker Compose takes `POSTGRES_PASSWORD` from the exported environment or, failing that,
from `.env` in the checkout. Native Podman runs take it only from the exported
environment and otherwise use `odoo`. They never read or source `.env`, because sourcing
would run it as shell code. Export `POSTGRES_PASSWORD` to use another value with Podman.
`config/odoo.conf`, which both engines mount into Odoo, sets `db_password = odoo`; keep
any override consistent with it.

## Input permissions

Rootless Podman maps the image's Odoo user outside the checkout owner, so bind-mounted
inputs must be readable by others. As before, the verifiers make the tracked public
inputs readable: `config/odoo.conf`, `addons/` and, for `./scripts/verify`, `scripts/`.
Each prior-source tree extracted with `git archive` is made readable as well. The
verifier then checks the mode bits of those inputs and the extracted trees. It stops
with status 2 if a umask, inherited default ACL or archive mode left a file without
other-read, or a directory without other-read and other-execute, permission.

The check covers mode bits only. It does not evaluate named ACL entries, SELinux labels
or symlink targets: symlinks are skipped, and a target outside a mounted tree is not
visible in the container. Such a denial still fails the run, but later, at the container
read, with a status other than 2. The verifier does not use `--userns=keep-id`, which
remaps large image layers on first use.

## SELinux

The verifier never relabels inputs (no `:z` or `:Z` mount option), never disables label
separation (`--security-opt label=disable`) and never changes host permissions or
policy. Where SELinux is enforcing, the existing labels of `config/odoo.conf`,
`addons/`, `scripts/probes/` and the prior-source trees under `TMPDIR` must already
allow rootless containers to read them. When `podman info` reports SELinux enabled, the
verifier prints a reminder. If the labels deny access, Odoo cannot read its
configuration or addons and the run fails. Granting that access is a host decision
outside the verifier.

## One run at a time

Podman runs of both verifiers take an `flock` on the rootless store directory that
`podman info` reports as `{{.Store.GraphRoot}}`, read exactly, including any leading or
trailing spaces. Every run that uses the same store serializes on it, whichever verifier
it is and whatever its `XDG_RUNTIME_DIR`; there is no separate lock file or override. A
second run exits with status 75 instead of overlapping. After taking the lock, the
verifier also exits with status 75, creating nothing, if any container, volume or
network labelled `odoo-agile-delivery.verify.project` survives from an earlier run or if
that inventory cannot be read. The verifier never adopts or removes another project's
resources. A run keeps the lock until its teardown finishes, even if the verifier itself
is killed.

### Survivors

A survivor means that a teardown did not finish (it failed or exceeded its deadline, its
guardian was killed, or the host failed) or that a killed run was still creating a
resource (see Limitations). Recover it as the same account and under the same lock, so
that no verifier can be running or start while you work. Read the store path exactly as
the verifiers do; they print it, shell-quoted, when they take the lock:

```bash
podman unshare true  # fails unless this CLI is the local rootless engine
# The closing '|' keeps the exact path, including trailing spaces.
store=$(podman info --format '{{.Store.GraphRoot}}|') && store=${store%|}
flock --nonblock --close "$store" bash  # exits 1 while a verifier holds the store
```

In that shell, inspect the survivors:

```bash
podman ps -a --filter label=odoo-agile-delivery.verify.project \
  --format '{{.ID}} {{.Names}} {{.Status}} {{.Labels}}'
podman volume ls --filter label=odoo-agile-delivery.verify.project
podman network ls --filter label=odoo-agile-delivery.verify.project
```

Keep any logs you need. Then remove only the listed resources of that project:
containers first, then its volumes and network. Leave unrelated containers, images and
volumes alone. Exit the shell to release the lock.

## Teardown and exit status

On every exit the verifier removes its own labelled containers, volumes and network,
then checks label-filtered container (including stopped), volume and network
inventories. A teardown guardian does this work. The verifier starts it, before the run
owns any resource, in its own session with `INT` and `TERM` ignored, so no stop to the
verifier's process group can reach it, and the guardian keeps the store lock until
teardown ends. When the verifier exits, or is stopped, it hands teardown to the guardian
and waits for it; if the verifier is killed, even by `SIGKILL`, the guardian tears down
on its own. Teardown, from the first inventory through removal and the final checks,
runs once and is bounded by `VERIFY_TEARDOWN_SECONDS` (default 300); one that exceeds it
is stopped.

The guardian takes its teardown code from the running verifier's memory and never reads
`scripts/lib/runtime.sh` again, so a rollback that removes or replaces that file during
a run does not disable teardown. It confirms that this code loaded before the verifier
creates anything; without that confirmation within 10 seconds, the verifier exits with
status 1 and creates nothing.

A failing phase keeps its exit status. Teardown that fails, leaves resources, exceeds
its deadline or whose inventory fails turns success into status 1; under Podman it also
points to the survivor procedure above. The first `INT` or `TERM` stops the run and
starts teardown; the verifier then exits with 130 or 143. A further stop during teardown
is recorded and honored afterwards: it turns an otherwise successful run into 130 or 143
and never overrides a failure. A stop that arrives as the verifier is already exiting is
handled as the first stop: teardown still runs once and the run reports 130 or 143. A
verifier killed by `SIGKILL` reports no status of its own. The same teardown applies to
Docker Compose projects.

## Limitations

- Neither the Compose files nor the Podman runs set CPU or memory limits. Rootless
  Podman on cgroups v1 cannot enforce such limits, so none are claimed.
- Builds need registry and network access. The floating `odoo:19.0` base used by
  `Dockerfile.verify` resolves separately on each host.
- Checkout images and build cache are kept between runs, as with Docker; the verifier
  never removes images or build cache.
- The OCA fixture uses an internal network under Podman; its Compose network is not
  internal.
- Prior-source trees and build temporary files use `TMPDIR`; point it at a filesystem
  with enough space.
- The Compose contract test is skipped where Docker Compose is not installed.
- If the teardown guardian is killed, nothing removes the project. The run then reports
  a failed teardown and never exits 0; under Podman the next run refuses to start until
  the resources are recovered.
- Under Docker Compose, teardown still reads the checkout's Compose files. If a rollback
  removes those during a run, removal fails; the final inventories still run and the run
  reports a failed teardown.
- If the verifier is killed with `SIGKILL` while an engine command is creating a
  resource, that command can outlive the guardian's final checks and leave the resource
  behind. The next Podman run refuses to start until it is recovered. Docker Compose
  runs have no such check; look for the `com.docker.compose.project` label instead.
