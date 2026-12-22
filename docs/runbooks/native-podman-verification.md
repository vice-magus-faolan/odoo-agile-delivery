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
tests or containers. Podman mode also exits with status 2 unless `podman --version`
reports the native Podman CLI and `podman info` reports rootless mode. It uses no
`podman-compose`, socket or Docker API shim.

## What stays the same

Both engines share one set of phases in `scripts/verify` and
`scripts/verify-oca-document-page`; only `scripts/lib/runtime.sh` knows how to call each
engine. CI selection (`--pr`, `--addons`, full and documentation-only), the five
prior-source populated upgrades, standalone and combined suites, native Project sharing
and browser tests, lifecycle and concurrency or crash probes, and the OCA Document Page
install, upgrade, uninstall and reinstall checks run unchanged. The OCA fixture still
pins OCA `knowledge` at `e4a12c0c99866a5850840941d6f7ae3b3b27280d`.

The Podman settings mirror `compose.yaml` with `compose.verify.yaml` and
`compose.oca-document-page.yaml`. `scripts/tests/test_runtime.py` compares them with the
resolved Compose configuration wherever Docker Compose is installed, including CI:

- each run owns a fresh project; its network, named volumes and containers carry the
  label `odoo-agile-delivery.verify.project=<project>`;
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
(default 180). A stopped database or an expired deadline fails the run with the
container log.

## Input permissions

Rootless Podman maps the image's Odoo user outside the checkout owner, so bind-mounted
inputs must be readable by others. As before, the verifiers make the tracked public
inputs readable: `config/odoo.conf`, `addons/` and, for `./scripts/verify`, `scripts/`.
Each prior-source tree extracted with `git archive` is made readable as well. The
verifier then checks those inputs and the extracted trees and stops with status 2 if a
umask, inherited ACL or archive mode left anything unreadable. It does not use
`--userns=keep-id`, which remaps large image layers on first use.

## One run at a time

Podman runs of both verifiers share an account-wide lock,
`$XDG_RUNTIME_DIR/odoo-agile-delivery-verify.lock` (override with `VERIFY_PODMAN_LOCK`).
A second run exits with status 75 instead of overlapping. After taking the lock, the
verifier also exits with status 75, creating nothing, if any container, volume or
network labelled `odoo-agile-delivery.verify.project` survives from an earlier run or if
that inventory cannot be read. The verifier never adopts or removes another project's
resources.

A survivor means a verifier was killed without teardown, for example by `SIGKILL` or
host failure. Inspect it with:

```bash
podman ps -a --filter label=odoo-agile-delivery.verify.project \
  --format '{{.ID}} {{.Names}} {{.Status}} {{.Labels}}'
podman volume ls --filter label=odoo-agile-delivery.verify.project
podman network ls --filter label=odoo-agile-delivery.verify.project
```

Confirm that no verifier still holds the lock and keep any logs you need. Then remove
only the listed resources of that project: containers first, then its volumes and
network. Leave unrelated containers, images and volumes alone.

## Teardown and exit status

On every exit the verifier removes its own labelled containers, volumes and network,
then checks label-filtered container (including stopped), volume and network
inventories. A failing phase keeps its exit status. Teardown that leaves resources, or
whose inventory fails, turns success into status 1. `INT` and `TERM` exit with 130 and
143 after teardown. A further stop during teardown is recorded; removal finishes in its
own session and the stop is honored afterwards. The same teardown applies to Docker
Compose projects.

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
