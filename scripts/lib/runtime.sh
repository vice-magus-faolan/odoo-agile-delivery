#!/usr/bin/env bash
# Container engine boundary shared by scripts/verify and
# scripts/verify-oca-document-page. Source it first, then call runtime_select
# before any other work. Entry points define ROOT, VERIFY_PROJECT_NAME, the
# Docker Compose command array COMPOSE (plus optional COMPOSE_RUN_OPTIONS) and
# choose a Podman profile, then call runtime_begin to own the run.
#
# Docker Compose is the default and CI engine. VERIFY_RUNTIME=podman selects
# native rootless Podman for the whole run: build, database, Odoo runs,
# inspection and teardown. There is no fallback between engines, no socket and
# no Docker API shim.

# Every Podman verification resource carries this label; its value is the
# owning project. Presence of the key from any project marks a survivor.
VERIFY_PROJECT_LABEL=odoo-agile-delivery.verify.project
# Exit status for a refused start (overlap, survivor or unreadable inventory).
VERIFY_REFUSED=75
VERIFY_TEARDOWN_STOP=0

runtime_select() {
    VERIFY_RUNTIME=${VERIFY_RUNTIME-docker}
    case $VERIFY_RUNTIME in
        docker)
            printf '%s\n' "Verification runtime: docker (Docker Compose)"
            ;;
        podman)
            podman_check_host || exit 2
            ;;
        *)
            printf 'Unsupported VERIFY_RUNTIME=%q; use docker (default) or podman.\n' "$VERIFY_RUNTIME" >&2
            exit 2
            ;;
    esac
    export VERIFY_RUNTIME
}

podman_check_host() {
    local version info
    if ! version=$(podman --version 2>/dev/null) || [[ $version != "podman version "* ]]; then
        printf '%s\n' "VERIFY_RUNTIME=podman requires the native podman CLI." >&2
        return 1
    fi
    if ! info=$(podman info --format '{{.Host.Security.Rootless}} {{.Host.CgroupsVersion}} {{.Host.CgroupManager}}'); then
        printf '%s\n' "Podman host inspection failed." >&2
        return 1
    fi
    if [[ $info != "true "* ]]; then
        printf 'VERIFY_RUNTIME=podman supports rootless Podman only (rootless, cgroups, manager: %s).\n' "$info" >&2
        return 1
    fi
    printf 'Verification runtime: podman (%s; rootless, cgroups, manager: %s)\n' "${version#podman version }" "${info#true }"
    printf '%s\n' "Podman runs configure no CPU or memory caps; none are claimed or enforced."
}

# Podman children must not inherit the account-wide lock: a long-lived helper
# such as the rootless pause process would otherwise keep it held.
runtime_podman() {
    if [[ -n ${VERIFY_LOCK_FD:-} ]]; then
        podman "$@" {VERIFY_LOCK_FD}>&-
    else
        podman "$@"
    fi
}

runtime_podman_bounded() {
    local seconds=$1
    shift
    if [[ -n ${VERIFY_LOCK_FD:-} ]]; then
        timeout "$seconds" podman "$@" {VERIFY_LOCK_FD}>&-
    else
        timeout "$seconds" podman "$@"
    fi
}

# Run a teardown command in its own session so that a later signal to the
# verifier's process group cannot interrupt removal half way.
runtime_isolated() {
    if [[ -n ${VERIFY_LOCK_FD:-} ]]; then
        setsid -w "$@" {VERIFY_LOCK_FD}>&-
    else
        setsid -w "$@"
    fi
}

# Normalize a Docker Hub short reference exactly as Docker does, so Podman
# never depends on host short-name aliases or search registries.
runtime_qualify_image() {
    local reference=$1 first
    if [[ $reference != */* ]]; then
        printf 'docker.io/library/%s\n' "$reference"
        return 0
    fi
    first=${reference%%/*}
    if [[ $first == *.* || $first == *:* || $first == localhost ]]; then
        printf '%s\n' "$reference"
    else
        printf 'docker.io/%s\n' "$reference"
    fi
}

runtime_dockerfile_base() {
    local base
    base=$(sed -n 's/^FROM[[:space:]]\{1,\}\([^[:space:]]\{1,\}\).*/\1/p' "$1" | head -n 1)
    if [[ -z $base ]]; then
        printf 'No FROM image in %s\n' "$1" >&2
        return 1
    fi
    printf '%s\n' "$base"
}

# Inputs bind-mounted read-only are read by the image's unprivileged user, which
# rootless Podman maps outside the checkout owner. Fail closed when umask, ACL
# inheritance or an archive left any input unreadable to others.
runtime_require_public_inputs() {
    local path unreadable
    for path in "$@"; do
        if ! unreadable=$(find "$path" \( -type d ! -perm -0005 -print -quit \) -o \( ! -type d ! -type l ! -perm -0004 -print -quit \)); then
            printf 'Verification input permission check failed: %s\n' "$path" >&2
            return 2
        fi
        if [[ -n $unreadable ]]; then
            printf 'Verification input is not readable by the container user: %s\n' "$unreadable" >&2
            return 2
        fi
    done
}

# Podman equivalents of compose.yaml with compose.verify.yaml. The contract test
# in scripts/tests/test_runtime.py compares these with `docker compose config`.
podman_profile_verify() {
    PODMAN_ODOO_DOCKERFILE=Dockerfile.verify
    PODMAN_ODOO_TAG=localhost/odoo-agile-delivery-verify:$VERIFY_IMAGE_TAG
    PODMAN_DB_IMAGE=postgres:17-alpine
    PODMAN_DB_PASSWORD=${POSTGRES_PASSWORD:-odoo}
    PODMAN_VOLUMES=(postgres-data odoo-data)
    PODMAN_DB_OPTIONS=(--volume "$VERIFY_PROJECT_NAME-postgres-data:/var/lib/postgresql/data")
    PODMAN_ODOO_OPTIONS=(
        --read-only --read-only-tmpfs=false --tmpfs /tmp
        --volume "$VERIFY_PROJECT_NAME-odoo-data:/var/lib/odoo"
        --volume "$ROOT/config/odoo.conf:/etc/odoo/odoo.conf:ro"
        --volume "$ROOT/scripts/probes:/mnt/probes:ro"
    )
}

# Podman equivalent of compose.oca-document-page.yaml. Its network is internal
# under Podman as well; the fixture never needs provider access at runtime.
podman_profile_oca_document_page() {
    PODMAN_ODOO_DOCKERFILE=fixtures/oca-document-page/Dockerfile
    PODMAN_ODOO_TAG=localhost/odoo-agile-oca-document-page-fixture:$VERIFY_IMAGE_TAG
    PODMAN_DB_IMAGE=postgres@sha256:b0f9560a2de083e2cc7382e75f808c7381a32852a7ec49117deedb300e552b24
    PODMAN_DB_PASSWORD=odoo
    PODMAN_VOLUMES=()
    PODMAN_DB_OPTIONS=(--tmpfs /var/lib/postgresql/data)
    PODMAN_ODOO_OPTIONS=(--volume "$ROOT/config/odoo.conf:/etc/odoo/odoo.conf:ro")
}

podman_acquire_lock() {
    local lock=${VERIFY_PODMAN_LOCK:-${XDG_RUNTIME_DIR:-$HOME/.cache}/odoo-agile-delivery-verify.lock}
    mkdir -p -- "$(dirname -- "$lock")"
    exec {VERIFY_LOCK_FD}>>"$lock"
    if ! flock -n "$VERIFY_LOCK_FD"; then
        printf 'Another Podman verification holds %s; refusing to overlap.\n' "$lock" >&2
        exit "$VERIFY_REFUSED"
    fi
    printf 'Holding Podman verification lock: %s\n' "$lock"
}

podman_inventory() {
    local kind=$1 filter="label=$2"
    case $kind in
        container) runtime_podman ps -aq --filter "$filter" ;;
        volume | network) runtime_podman "$kind" ls -q --filter "$filter" ;;
    esac
}

# The lock serializes verifier processes, not resources that outlive a killed
# run. Refuse rather than adopt or remove another project's survivors.
podman_refuse_survivors() {
    local kind resources
    for kind in container volume network; do
        if ! resources=$(podman_inventory "$kind" "$VERIFY_PROJECT_LABEL"); then
            printf 'Podman %s inventory failed; refusing to start.\n' "$kind" >&2
            exit "$VERIFY_REFUSED"
        fi
        if [[ -n $resources ]]; then
            printf 'Podman verification %s resources survive another run; refusing to start. See README (native rootless Podman) for recovery.\n%s\n' "$kind" "$resources" >&2
            exit "$VERIFY_REFUSED"
        fi
    done
}

podman_create_project() {
    local name label="$VERIFY_PROJECT_LABEL=$VERIFY_PROJECT_NAME"
    runtime_podman network create --internal --label "$label" "$VERIFY_PROJECT_NAME" >/dev/null
    for name in "${PODMAN_VOLUMES[@]}"; do
        runtime_podman volume create --label "$label" "$VERIFY_PROJECT_NAME-$name" >/dev/null
    done
}

runtime_begin() {
    if [[ $VERIFY_RUNTIME == podman ]]; then
        podman_acquire_lock
        podman_refuse_survivors
    fi
    printf 'Owning fresh disposable verification project: %s\n' "$VERIFY_PROJECT_NAME"
    trap cleanup_verification_resources EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    if [[ $VERIFY_RUNTIME == podman ]]; then
        podman_create_project
    fi
}

runtime_build_odoo() {
    if [[ $VERIFY_RUNTIME == docker ]]; then
        "${COMPOSE[@]}" build odoo
        return $?
    fi
    local base iidfile status=0
    base=$(runtime_dockerfile_base "$ROOT/$PODMAN_ODOO_DOCKERFILE")
    iidfile=$(mktemp)
    runtime_podman build --from "$(runtime_qualify_image "$base")" --file "$ROOT/$PODMAN_ODOO_DOCKERFILE" \
        --tag "$PODMAN_ODOO_TAG" --iidfile "$iidfile" "$ROOT" || status=$?
    RUNTIME_ODOO_IMAGE=$(<"$iidfile")
    unlink -- "$iidfile"
    if (( status != 0 )) || [[ -z $RUNTIME_ODOO_IMAGE ]]; then
        printf 'Podman image build failed: %s\n' "$PODMAN_ODOO_TAG" >&2
        return $(( status ? status : 1 ))
    fi
    # Later runs use the built ID, not the tag, so a rebuild cannot swap images.
    printf 'Podman Odoo image: %s %s\n' "$PODMAN_ODOO_TAG" "$RUNTIME_ODOO_IMAGE"
}

runtime_start_db() {
    if [[ $VERIFY_RUNTIME == docker ]]; then
        "${COMPOSE[@]}" up -d --wait db
        return $?
    fi
    runtime_podman run --detach --pull=missing --name "$VERIFY_PROJECT_NAME-db" \
        --label "$VERIFY_PROJECT_LABEL=$VERIFY_PROJECT_NAME" \
        --network "$VERIFY_PROJECT_NAME" --network-alias db \
        --env POSTGRES_DB=postgres --env POSTGRES_USER=odoo --env POSTGRES_PASSWORD="$PODMAN_DB_PASSWORD" \
        "${PODMAN_DB_OPTIONS[@]}" "$(runtime_qualify_image "$PODMAN_DB_IMAGE")" >/dev/null
    podman_wait_for_db
}

# Rootless Podman schedules healthchecks through systemd, which is not
# assumed. Poll the Compose healthcheck command plus a real TCP query through
# the internal network alias, within a bounded deadline.
podman_wait_for_db() {
    local container="$VERIFY_PROJECT_NAME-db" limit=${VERIFY_DB_READY_SECONDS:-180} started=$SECONDS state
    while (( SECONDS - started < limit )); do
        state=$(runtime_podman inspect --format '{{.State.Status}}' "$container") || return $?
        if [[ $state != running ]]; then
            printf 'Podman database container stopped before readiness (%s).\n' "$state" >&2
            runtime_podman logs --tail 50 "$container" >&2 || true
            return 1
        fi
        if podman_db_ready "$container"; then
            printf 'Podman database ready after %ss (TCP query through the internal alias db).\n' "$(( SECONDS - started ))"
            return 0
        fi
        sleep 2
    done
    printf 'Podman database was not ready within %ss.\n' "$limit" >&2
    runtime_podman logs --tail 50 "$container" >&2 || true
    return 1
}

podman_db_ready() {
    local container=$1 answer
    runtime_podman_bounded 10 exec "$container" pg_isready -h 127.0.0.1 -U odoo -d postgres >/dev/null 2>&1 || return $?
    answer=$(runtime_podman_bounded 10 exec --env PGPASSWORD="$PODMAN_DB_PASSWORD" "$container" \
        psql -h db -U odoo -d postgres -Atqc 'SELECT 1' 2>/dev/null) || return $?
    [[ $answer == 1 ]]
}

runtime_db_exec() {
    if [[ $VERIFY_RUNTIME == docker ]]; then
        "${COMPOSE[@]}" exec -T db "$@"
    else
        runtime_podman exec --interactive "$VERIFY_PROJECT_NAME-db" "$@"
    fi
}

# runtime_odoo [--stdin] [--addons DIR] -- COMMAND...
# Run one disposable Odoo container. --stdin attaches piped input; --addons
# replaces the checkout addons mount, for example with a prior source tree.
runtime_odoo() {
    local stdin=0 addons=""
    while [[ $1 != -- ]]; do
        case $1 in
            --stdin) stdin=1; shift ;;
            --addons) addons=$2; shift 2 ;;
            *) printf 'runtime_odoo: unknown option %s\n' "$1" >&2; return 2 ;;
        esac
    done
    shift
    local -a args
    if [[ $VERIFY_RUNTIME == docker ]]; then
        args=(run --rm "${COMPOSE_RUN_OPTIONS[@]}")
        if (( stdin )); then args+=(-T); fi
        if [[ -n $addons ]]; then args+=(-v "$addons:/mnt/extra-addons:ro"); fi
        "${COMPOSE[@]}" "${args[@]}" odoo "$@"
        return $?
    fi
    args=(run --rm --label "$VERIFY_PROJECT_LABEL=$VERIFY_PROJECT_NAME" --network "$VERIFY_PROJECT_NAME"
        --env HOST=db --env PORT=5432 --env USER=odoo --env PASSWORD="$PODMAN_DB_PASSWORD"
        "${PODMAN_ODOO_OPTIONS[@]}" --volume "${addons:-$ROOT/addons}:/mnt/extra-addons:ro")
    if (( stdin )); then args+=(--interactive); fi
    runtime_podman "${args[@]}" "$RUNTIME_ODOO_IMAGE" "$@"
}

# Remove only resources labelled for this project: containers first, then the
# volumes and network they used.
podman_remove_project() {
    local kind failed=0 listed
    local -a resources grace
    for kind in container volume network; do
        if ! listed=$(podman_inventory "$kind" "$VERIFY_PROJECT_LABEL=$VERIFY_PROJECT_NAME"); then
            failed=1
            continue
        fi
        mapfile -t resources <<< "$listed"
        if [[ -n ${resources[0]} ]]; then
            # PostgreSQL may need more than the default 10s for its final checkpoint.
            grace=()
            if [[ $kind == container ]]; then grace=(--time 60); fi
            runtime_isolated podman "$kind" rm -f "${grace[@]}" "${resources[@]}" >/dev/null || failed=1
        fi
    done
    return "$failed"
}

runtime_remove_project() {
    if [[ $VERIFY_RUNTIME == docker ]]; then
        runtime_isolated "${COMPOSE[@]}" down --volumes --remove-orphans
    else
        podman_remove_project
    fi
}

# Report this project's remaining resources of one kind. Teardown calls this
# from the EXIT trap, where a bare `return` would report the pre-trap status.
runtime_inventory() {
    local kind=$1 flags=-q
    if [[ $VERIFY_RUNTIME == podman ]]; then
        podman_inventory "$kind" "$VERIFY_PROJECT_LABEL=$VERIFY_PROJECT_NAME"
    else
        if [[ $kind == container ]]; then flags=-aq; fi
        docker "$kind" ls "$flags" --filter "label=com.docker.compose.project=$VERIFY_PROJECT_NAME"
    fi
}

cleanup_verification_resources() {
    local status=$? failed=0 kind resources
    trap - EXIT
    # Record a stop during teardown and honor it only after removal finishes.
    trap 'VERIFY_TEARDOWN_STOP=130' INT
    trap 'VERIFY_TEARDOWN_STOP=143' TERM
    printf 'Verification teardown started: %s (status %s)\n' "$VERIFY_PROJECT_NAME" "$status" >&2
    runtime_remove_project || failed=1
    for kind in container volume network; do
        if ! resources=$(runtime_inventory "$kind"); then
            printf 'Verification %s absence query failed: %s\n' "$kind" "$VERIFY_PROJECT_NAME" >&2
            failed=1
        elif [[ -n $resources ]]; then
            printf 'Verification %s resources remain for %s:\n%s\n' "$kind" "$VERIFY_PROJECT_NAME" "$resources" >&2
            failed=1
        fi
    done
    if (( failed )); then
        printf 'Verification teardown failed; original verification status: %s\n' "$status" >&2
        (( status != 0 )) || status=1
    else
        printf 'Verification teardown complete: %s (no containers, volumes or networks)\n' "$VERIFY_PROJECT_NAME" >&2
    fi
    if (( VERIFY_TEARDOWN_STOP )); then
        printf 'Stop signal received during teardown; honored after teardown (status %s).\n' "$VERIFY_TEARDOWN_STOP" >&2
        (( status != 0 )) || status=$VERIFY_TEARDOWN_STOP
    fi
    exit "$status"
}
