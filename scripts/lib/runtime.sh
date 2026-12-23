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
# Teardown starts once, from the EXIT trap or the first INT/TERM, whichever
# comes first. Later stops are only recorded (latest status and a count).
VERIFY_TEARDOWN_STARTED=0
VERIFY_TEARDOWN_STOP=0
VERIFY_STOP_COUNT=0
VERIFY_RUNBOOK=docs/runbooks/native-podman-verification.md
# Every function teardown needs. runtime_start_guard hands the guardian these
# definitions as text; it has no other access to this file, so keep them complete.
VERIFY_TEARDOWN_FUNCTIONS=(
    runtime_guard runtime_teardown runtime_remove_project runtime_inventory
    podman_remove_project podman_inventory runtime_podman
)

runtime_select() {
    VERIFY_RUNTIME=${VERIFY_RUNTIME-docker}
    case $VERIFY_RUNTIME in
        docker | podman) ;;
        *)
            printf 'Unsupported VERIFY_RUNTIME=%q; use docker (default) or podman.\n' "$VERIFY_RUNTIME" >&2
            exit 2
            ;;
    esac
    runtime_check_teardown || exit 2
    if [[ $VERIFY_RUNTIME == podman ]]; then
        podman_check_host || exit 2
    else
        printf '%s\n' "Verification runtime: docker (Docker Compose)"
    fi
    export VERIFY_RUNTIME
}

# Teardown runs under setsid --wait (util-linux) and timeout --kill-after (GNU
# coreutils) within VERIFY_TEARDOWN_SECONDS. Run exactly that mechanism once
# before the run owns anything, so a missing or incompatible tool or an invalid
# deadline cannot first surface after resources exist. timeout treats 0 as no
# limit, so the deadline must be a positive whole number of seconds.
runtime_check_teardown() {
    VERIFY_TEARDOWN_SECONDS=${VERIFY_TEARDOWN_SECONDS:-300}
    if [[ ! $VERIFY_TEARDOWN_SECONDS =~ ^[1-9][0-9]{0,8}$ ]]; then
        printf 'VERIFY_TEARDOWN_SECONDS must be a whole number of seconds from 1 to 999999999, not %q.\n' \
            "$VERIFY_TEARDOWN_SECONDS" >&2
        return 1
    fi
    if ! setsid -w timeout -k 10 "$VERIFY_TEARDOWN_SECONDS" true; then
        printf 'Verification teardown requires setsid --wait (util-linux) and timeout --kill-after (GNU coreutils); see %s.\n' \
            "$VERIFY_RUNBOOK" >&2
        return 1
    fi
}

# Native mode must be the local rootless engine before any command can reach
# a service. `podman unshare` exists only in the local client and works only
# rootless. A remote client (CONTAINER_HOST, CONTAINER_CONNECTION, an
# `engine.remote` default in containers.conf, or podman-remote) rejects it
# without setting up a connection.
podman_check_host() {
    local version info rootless remote selinux cgroups manager store
    if [[ -n ${CONTAINER_HOST+set}${CONTAINER_CONNECTION+set} ]]; then
        printf '%s\n' "VERIFY_RUNTIME=podman uses the local engine only; unset CONTAINER_HOST and CONTAINER_CONNECTION." >&2
        return 1
    fi
    if ! version=$(podman --version 2>/dev/null) || [[ $version != "podman version "* ]]; then
        printf '%s\n' "VERIFY_RUNTIME=podman requires the native podman CLI." >&2
        return 1
    fi
    if ! podman unshare true; then
        printf 'VERIFY_RUNTIME=podman requires the local rootless engine; this CLI is remote or rootful. See %s.\n' "$VERIFY_RUNBOOK" >&2
        return 1
    fi
    # The store directory comes last, between ' |' and a closing '|', so it is
    # read exactly, leading and trailing spaces included. Manual recovery reads
    # it the same way (see the runbook), so both lock the same directory.
    if ! info=$(podman info --format '{{.Host.Security.Rootless}} {{.Host.ServiceIsRemote}} {{.Host.Security.SELinuxEnabled}} {{.Host.CgroupsVersion}} {{.Host.CgroupManager}} |{{.Store.GraphRoot}}|'); then
        printf '%s\n' "Podman host inspection failed." >&2
        return 1
    fi
    if [[ $info != *' |'*'|' ]]; then
        printf 'Unexpected podman info output; refusing to start: %q\n' "$info" >&2
        return 1
    fi
    read -r rootless remote selinux cgroups manager <<< "${info%% |*}"
    store=${info#* |}
    store=${store%|}
    if [[ $rootless != true || $remote != false ]]; then
        printf 'VERIFY_RUNTIME=podman supports local rootless Podman only (rootless %s, remote %s).\n' "$rootless" "$remote" >&2
        return 1
    fi
    if [[ $store != /* || ! -d $store ]]; then
        printf 'Podman reports no usable store directory (GraphRoot %q); refusing to start.\n' "$store" >&2
        return 1
    fi
    VERIFY_PODMAN_STORE=$store
    printf 'Verification runtime: podman (%s; local rootless, cgroups %s, manager %s, store %q)\n' \
        "${version#podman version }" "$cgroups" "$manager" "$store"
    printf '%s\n' "Podman runs configure no CPU or memory caps; none are claimed or enforced."
    if [[ $selinux == true ]]; then
        printf 'SELinux is enabled: inputs are mounted without relabeling and must already be readable by containers (%s).\n' "$VERIFY_RUNBOOK"
    fi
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

# runtime_podman_bounded SECONDS ARGS...: TERM podman after SECONDS (never 0,
# which means no limit) and KILL it 2s later if it is still there.
runtime_podman_bounded() {
    local seconds=$1
    shift
    if [[ -n ${VERIFY_LOCK_FD:-} ]]; then
        timeout -k 2 "$seconds" podman "$@" {VERIFY_LOCK_FD}>&-
    else
        timeout -k 2 "$seconds" podman "$@"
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
# inheritance or an archive left any input without the other-read mode bits.
# Named ACL entries, SELinux labels and symlink targets are not evaluated; such
# a denial fails later at the container read (see the runbook).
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
# Unlike Compose, the native profile never reads or sources .env: only an
# exported POSTGRES_PASSWORD overrides the default.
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

# Lock the rootless store directory itself, so runs that share a store
# serialize whatever their XDG_RUNTIME_DIR or entry point. Manual recovery
# takes the same lock (see the runbook).
podman_acquire_lock() {
    local store=$VERIFY_PODMAN_STORE
    if ! exec {VERIFY_LOCK_FD}<"$store"; then
        printf 'Cannot open the Podman store %q for locking; refusing to start.\n' "$store" >&2
        exit "$VERIFY_REFUSED"
    fi
    if ! flock -n "$VERIFY_LOCK_FD"; then
        printf 'Another Podman verification or recovery holds the store %q; refusing to overlap.\n' "$store" >&2
        exit "$VERIFY_REFUSED"
    fi
    printf 'Holding Podman verification lock on store: %q\n' "$store"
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
            printf 'Podman verification %s resources survive another run; refusing to start. Recover them as described in %s (Survivors).\n%s\n' "$kind" "$VERIFY_RUNBOOK" "$resources" >&2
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
    # A stop before the handlers below are set ends the run with nothing to
    # remove; the guardian then finds no project resources.
    runtime_start_guard
    printf 'Owning fresh disposable verification project: %s\n' "$VERIFY_PROJECT_NAME"
    trap 'runtime_stop 130' INT
    trap 'runtime_stop 143' TERM
    trap runtime_on_exit EXIT
    if [[ $VERIFY_RUNTIME == podman ]]; then
        podman_create_project
    fi
}

# Start the teardown guardian before the run owns anything. It enters its own
# session with INT and TERM ignored, so no stop to the verifier's process group
# can reach it, and it inherits the store lock. It waits until the verifier
# requests teardown or exits, even by SIGKILL, then runs the bounded teardown
# once. Teardown therefore never has to launch a process while a stop could be
# lost. Bash keeps the coprocess pipe close-on-exec, so engine helpers that
# outlive a command never hold it open.
#
# The guardian runs code captured from this shell and never reads this file, so
# a rollback that removes or replaces the file mid-run cannot disable teardown.
# It confirms on descriptor 3 that the code loaded. Without that confirmation
# the run ends here, before it owns anything.
runtime_start_guard() {
    local stdout ready program
    # The program defines the functions, then runs the one its arguments name.
    if ! program=$(
        declare -p VERIFY_PROJECT_LABEL &&
            declare -f "${VERIFY_TEARDOWN_FUNCTIONS[@]}" &&
            printf '%s\n' '"$@"'
    ); then
        printf '%s\n' "The teardown code is incomplete; refusing to start." >&2
        exit 1
    fi
    exec {stdout}>&1
    coproc VERIFY_GUARD {
        trap '' INT TERM
        export VERIFY_LOCK_FD=${VERIFY_LOCK_FD:-}
        exec setsid -w bash -c "$program" runtime-guard \
            runtime_guard "$program" "$VERIFY_TEARDOWN_SECONDS" "$VERIFY_PROJECT_NAME" "${COMPOSE[@]}" \
            3>&1 >&"$stdout" {stdout}>&-
    }
    exec {stdout}>&-
    # Bash unsets the coprocess variables once it reaps the guardian.
    VERIFY_GUARD_CHILD=${VERIFY_GUARD_PID:-}
    ready=${VERIFY_GUARD[0]:-}
    # A guardian that fails to load ends the pipe; one that hangs times out,
    # then sees end of input when this shell exits.
    if [[ -z $VERIFY_GUARD_CHILD || -z $ready ]] || ! IFS= read -r -t 10 _ <&"$ready"; then
        printf '%s\n' "The teardown guardian did not start; refusing to start." >&2
        exit 1
    fi
}

# runtime_guard PROGRAM SECONDS PROJECT COMPOSE...: the guardian's body.
# PROGRAM is the text this process was itself loaded from.
runtime_guard() {
    local program=$1 seconds=$2
    shift 2
    printf 'ready\n' >&3
    exec 3>&-
    # A request line or end of input (the verifier is gone) starts teardown.
    IFS= read -r _ || true
    exec timeout -k 10 "$seconds" bash -c "$program" runtime-teardown \
        runtime_teardown "$@" </dev/null
}

# INT and TERM handler. The first stop of a running verifier starts teardown
# itself, so no stop can end the run without it, including one that arrives
# as the EXIT trap begins. Once teardown has started a stop is only recorded,
# then honored after teardown.
runtime_stop() {
    if (( VERIFY_TEARDOWN_STARTED++ )); then
        VERIFY_TEARDOWN_STOP=$1
        VERIFY_STOP_COUNT=$(( VERIFY_STOP_COUNT + 1 ))
        return 0
    fi
    cleanup_verification_resources "$1"
}

runtime_on_exit() {
    local status=$?
    if (( VERIFY_TEARDOWN_STARTED++ )); then
        return "$status"
    fi
    cleanup_verification_resources "$status"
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
# the internal network alias. Every command is bounded by the time left, and a
# success at or after the deadline counts as a timeout.
podman_wait_for_db() {
    local container="$VERIFY_PROJECT_NAME-db" limit=${VERIFY_DB_READY_SECONDS:-180} started=$SECONDS
    local deadline state seconds
    deadline=$(( started + limit ))
    while seconds=$(podman_remaining "$deadline" 10); do
        if ! state=$(runtime_podman_bounded "$seconds" inspect --format '{{.State.Status}}' "$container"); then
            printf '%s\n' "Podman database inspection failed or exceeded the readiness deadline." >&2
            return 1
        fi
        if [[ $state != running ]]; then
            printf 'Podman database container stopped before readiness (%s).\n' "$state" >&2
            podman_db_logs "$container"
            return 1
        fi
        if podman_db_ready "$container" "$deadline" && (( SECONDS < deadline )); then
            printf 'Podman database ready after %ss (TCP query through the internal alias db).\n' "$(( SECONDS - started ))"
            return 0
        fi
        seconds=$(podman_remaining "$deadline" 2) || break
        sleep "$seconds"
    done
    printf 'Podman database was not ready within %ss.\n' "$limit" >&2
    podman_db_logs "$container"
    return 1
}

# Show the last database log lines before teardown removes them. They are
# optional: a stalled engine must not hold up teardown or the store lock, so
# they get a short bound of their own, as no readiness time may be left.
podman_db_logs() {
    runtime_podman_bounded 5 logs --tail 50 "$1" >&2 || true
}

# podman_remaining DEADLINE CAP: print whole seconds left before DEADLINE, at
# most CAP; fail once none remain (timeout 0 would mean no bound at all).
podman_remaining() {
    local seconds=$(( $1 - SECONDS ))
    (( seconds > 0 )) || return 1
    printf '%s\n' "$(( seconds < $2 ? seconds : $2 ))"
}

podman_db_ready() {
    local container=$1 deadline=$2 answer seconds
    seconds=$(podman_remaining "$deadline" 10) || return 1
    runtime_podman_bounded "$seconds" exec "$container" pg_isready -h 127.0.0.1 -U odoo -d postgres >/dev/null 2>&1 || return $?
    seconds=$(podman_remaining "$deadline" 10) || return 1
    answer=$(runtime_podman_bounded "$seconds" exec --env PGPASSWORD="$PODMAN_DB_PASSWORD" "$container" \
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
            runtime_podman "$kind" rm -f "${grace[@]}" "${resources[@]}" >/dev/null || failed=1
        fi
    done
    return "$failed"
}

runtime_remove_project() {
    if [[ $VERIFY_RUNTIME == docker ]]; then
        "${COMPOSE[@]}" down --volumes --remove-orphans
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

# runtime_teardown PROJECT COMPOSE...: remove the project, then confirm by
# label that no container (including stopped), volume or network remains.
# Runs only inside the guardian (runtime_guard).
runtime_teardown() {
    local failed=0 kind resources
    VERIFY_PROJECT_NAME=$1
    shift
    COMPOSE=("$@")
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
    return "$failed"
}

# Ask the guardian to tear down and wait for its own exit status: 0, 1 for a
# failed teardown, 124 or 137 past the deadline, 125 to 127 if it could not
# run. The whole teardown, from inventory through the final checks, runs there
# within VERIFY_TEARDOWN_SECONDS and keeps the store lock; its engine calls do
# not hold the lock.
runtime_await_teardown() {
    local fd=${VERIFY_GUARD[1]:-} status stops
    # If the guardian is already gone, the request must not kill the verifier
    # with SIGPIPE; wait still reports how the guardian ended.
    trap '' PIPE
    if [[ -n $fd ]]; then
        printf 'teardown\n' >&"$fd" 2>/dev/null || true
        exec {fd}>&-
    fi
    while :; do
        stops=$VERIFY_STOP_COUNT
        status=0
        wait "$VERIFY_GUARD_CHILD" || status=$?
        # A stop recorded meanwhile interrupts wait with that stop's status,
        # 130 or 143, which the guardian never returns: wait again for the
        # guardian itself instead of reporting the interruption.
        if (( VERIFY_STOP_COUNT == stops || (status != 130 && status != 143) )); then
            return "$status"
        fi
    done
}

# cleanup_verification_resources STATUS: tear down once, then exit with the
# original status unless teardown failed or a stop arrived during it.
cleanup_verification_resources() {
    local status=$1 teardown=0
    trap - EXIT
    printf 'Verification teardown started: %s (status %s)\n' "$VERIFY_PROJECT_NAME" "$status" >&2
    runtime_await_teardown || teardown=$?
    if (( teardown )); then
        if (( teardown == 124 || teardown == 137 )); then
            printf 'Verification teardown exceeded %ss and was stopped; resources may remain.\n' "$VERIFY_TEARDOWN_SECONDS" >&2
        fi
        printf 'Verification teardown failed; original verification status: %s\n' "$status" >&2
        if [[ $VERIFY_RUNTIME == podman ]]; then
            printf 'Recover remaining resources as described in %s (Survivors).\n' "$VERIFY_RUNBOOK" >&2
        fi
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
