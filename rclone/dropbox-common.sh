#!/bin/bash
# Shared upload budget for the Wi-Fi-only farm. Source from the backup scripts.

acquire_dropbox_lock() {
    local lock_file="${1:-/srv/farm/logs/farm-dropbox-upload.lock}"
    local status




    exec 9>>"$lock_file"
    if flock --exclusive --nonblock --conflict-exit-code 75 9; then
        return 0
    else
        status=$?
        if [ "$status" -ne 75 ]; then
            echo "ERROR: cannot acquire Dropbox upload lock (exit $status)"
            return "$status"
        fi
    fi
    echo "Waiting for the other Dropbox backup to finish..."
    flock --exclusive 9
}

# Set to 1 by run_dropbox_upload when an upload finished but skipped items after
# temporary errors only. The caller then exits successfully but must NOT advance
# its success heartbeat, so the freshness alert still fires if skips persist.
DROPBOX_UPLOAD_SKIPPED=0

# Read an rclone log on stdin and print "<temporary> <other>" ERROR-line counts.
# Temporary means a retry on the next run should succeed: a source file changed
# while it was uploading (Syncthing or Blender writing it), Dropbox returned a 5xx
# page or garbage instead of JSON, or the network dropped. Summary lines that only
# repeat earlier errors are ignored. Anything unrecognised counts as other.
classify_rclone_errors() {
    awk '
        function settle() {
            if (html) { if (server) temporary++; else other++ }
            html = server = 0
        }
        /^[0-9][0-9][0-9][0-9]\/[0-9][0-9]\/[0-9][0-9] / { settle() }
        html && /Error \(5[0-9][0-9]\)/ { server = 1 }
        / ERROR : / {
            line = tolower($0)
            if (line ~ /attempt [0-9]+\/[0-9]+ (failed|succeeded)|not deleting (files|directories) as there were io errors/) next
            # Dropbox error pages are HTML; the status code comes a few lines later.
            if (line ~ /<!doctype html>$/) { html = 1; next }
            # "unexpected error occurred" is the plain-text body of a Dropbox 5xx reply.
            if (line ~ /source file is being updated|corrupted on transfer|looking for beginning of value|unexpected error occurred|too_many_requests|too_many_write_operations|internal_error|service unavailable|bad gateway|gateway timeout|status code 5[0-9][0-9]|connection reset by peer|i\/o timeout|tls handshake timeout|unexpected eof|context deadline exceeded|temporary failure in name resolution|network is unreachable/) temporary++
            else other++
        }
        END { settle(); print temporary + 0, other + 0 }'
}

# Flags every Dropbox upload shares. --no-update-modtime: Dropbox can change a
# file's date only by deleting and re-uploading it, so after a server-side rename
# (--track-renames) or a touched file rclone would archive the copy and upload it
# again. On 2026-11-26..28 that looped over the 87k Noise Sim cache files of a
# renamed episode folder (tone_intro -> genesis) and every run hit the time limit.
DROPBOX_FLAGS=(--bwlimit 1M --transfers 1 --checkers 2 --fast-list --no-update-modtime --log-level INFO)
# The check pass normally takes minutes; it only uploads what a batch missed.
DROPBOX_CHECK_LIMIT="${DROPBOX_CHECK_LIMIT:-1h}"

# Upload in two passes. Dropbox limits write operations per account, and with one
# transfer the default (sync) batching commits every file on its own, so folders of
# small files hit too_many_write_operations and crawl. The upload pass commits in
# async batches of up to 100 files, which rclone does not confirm; the check pass
# then syncs again in the default mode, confirming every file and re-uploading any
# a batch dropped. Only the check pass decides success, skip or failure.
run_dropbox_upload() {
    local duration="$1"
    shift
    local status capture temporary other

    echo "Dropbox upload budget: 1 MiB/s, one transfer, time limit $duration"
    echo "Upload pass: commits in batches of up to 100 files"
    if timeout --kill-after=1m "$duration" rclone sync "$@" "${DROPBOX_FLAGS[@]}" \
        --dropbox-batch-mode async --dropbox-batch-size 100 2>&1; then
        :
    else
        status=$?
        # Errors (1, or 5 for temporary ones) are retried by the check pass; a time
        # limit (124, or 137 after the kill), a usage error or a fatal error fails now.
        if [ "$status" -ne 1 ] && [ "$status" -ne 5 ]; then
            echo "ERROR: Dropbox upload failed (exit $status; 124 means time limit reached)"
            return "$status"
        fi
        echo "Upload pass ended with errors (exit $status); the check pass retries them"
    fi

    echo "Check pass: confirming every file (time limit $DROPBOX_CHECK_LIMIT)"
    capture="$(mktemp)"
    if timeout --kill-after=1m "$DROPBOX_CHECK_LIMIT" rclone sync "$@" "${DROPBOX_FLAGS[@]}" \
        2>&1 | tee "$capture"; then
        rm -f "$capture"
        return 0
    else
        status=${PIPESTATUS[0]}
    fi
    if [ "$status" -eq 0 ]; then
        rm -f "$capture"
        return 0
    fi

    read -r temporary other < <(classify_rclone_errors < "$capture")
    rm -f "$capture"
    # rclone exits 1 (uncategorised) or 5 (temporary) for these; a timeout (124),
    # usage error or fatal error always fails the run.
    if { [ "$status" -eq 1 ] || [ "$status" -eq 5 ]; } && [ "$temporary" -gt 0 ] && [ "$other" -eq 0 ]; then
        DROPBOX_UPLOAD_SKIPPED=1
        echo "WARNING: Dropbox upload skipped $temporary item(s) after temporary errors" \
            "(files changing during upload or Dropbox server errors); the next run retries them"
        return 0
    fi
    echo "ERROR: Dropbox upload failed (exit $status; 124 means time limit reached)"
    return "$status"
}
