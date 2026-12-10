"""Exercise backup serialization and failure handling without network or source data."""

import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest


HERE = Path(__file__).resolve().parent

# Shape of the 2026-11-20 failure: a file changing mid-upload, then Dropbox 5xx replies (plain text and HTML pages).
TEMPORARY_LOG = """\
2026/11/20 18:41:04 ERROR : rig.blend: corrupted on transfer: DropboxHash hash differ "a" vs "b"
2026/11/20 18:41:05 ERROR : rig.blend1: Failed to copy: upload failed: Post "https://content.dropboxapi.com/2/files/upload_session/start": can't copy - source file is being updated (size changed from 1 to 2)
2026/11/20 20:06:39 ERROR : data/storyboards/.objects/03: error reading destination directory: unexpected error occurred
2026/11/20 19:22:59 ERROR : Dropbox root 'farm/production': not deleting files as there were IO errors
2026/11/20 19:22:59 ERROR : Attempt 1/3 failed with 2 errors and: upload failed: can't copy - source file is being updated
2026/11/20 19:48:42 ERROR : data/storyboards/.objects/d8: error reading destination directory: <!DOCTYPE html>
<div id="errorbox">
<h1>Error (500)</h1>Something went wrong.
</div>
2026/11/20 19:48:42 ERROR : Attempt 3/3 failed with 5 errors and: march failed with 4 error(s): first error: <!DOCTYPE html>
<h1>Error (500)</h1>Something went wrong.
2026/11/20 19:48:42 Failed to sync with 5 errors: last error was: march failed
"""


class DropboxUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.events = self.root / "events.jsonl"
        self.lock = self.root / "upload.lock"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "snapshot.db").write_text("test fixture")
        for name in ("dropbox-common.sh", "production-to-dropbox.sh", "databases-to-dropbox.sh",
                     "library_backup.py"):
            script = (HERE / name).read_text()
            for old, new in {
                "/srv/farm/logs/farm-dropbox-upload.lock": str(self.lock),
                "/srv/farm/assets/images/library": str(self.root / "thumbnails"),
                "/srv/farm/audio/libraries": str(self.root / "published"),
                "/srv/farm/tmp/library-backup": str(self.root / "stage"),
                "/srv/farm/production": str(self.source),
                "/var/backups/data/databases": str(self.source),
                "/var/log/farm-dropbox-sync.log": str(self.root / "production.log"),
                "/srv/farm/logs/farm-dropbox-db-sync.log": str(self.root / "database.log"),
                "/srv/farm/logs/farm-dropbox-sync.stamp": str(self.root / "production.stamp"),
                "/srv/farm/logs/farm-dropbox-db-sync.stamp": str(self.root / "database.stamp"),
            }.items():
                script = script.replace(old, new)
            (self.scripts / name).write_text(script)
        (self.scripts / "exclude.txt").write_text("")
        self.make_executable("rclone", """#!/usr/bin/python3
import json, os, sys, time
from pathlib import Path
if sys.argv[1] == 'listremotes':
    print('dropbox:')
    raise SystemExit(0)
assert sys.argv[1] == 'sync', sys.argv
def record(event):
    with open(os.environ['TEST_EVENTS'], 'a') as f:
        f.write(json.dumps({'event': event, 'job': os.environ['TEST_JOB'],
                            'pid': os.getpid(), 'args': sys.argv[1:]}) + '\\n')
record('start')
time.sleep(float(os.environ.get('TEST_UPLOAD_SECONDS', '0.1')))
# The upload pass (async batches) can be given its own result.
upload_pass = '--dropbox-batch-mode' in sys.argv
prefix = 'TEST_ASYNC_' if upload_pass and 'TEST_ASYNC_EXIT' in os.environ else 'TEST_UPLOAD_'
sys.stderr.write(os.environ.get(prefix + 'OUTPUT', ''))
record('end')
# One source can be given its own exit code (the libraries upload past its time limit).
if os.environ.get('TEST_SOURCE') == sys.argv[2]:
    raise SystemExit(int(os.environ['TEST_SOURCE_EXIT']))
raise SystemExit(int(os.environ.get(prefix + 'EXIT', '0')))
""")
        self.make_executable("redis-cli", """#!/usr/bin/python3
import sys
from pathlib import Path
assert sys.argv[1] == '--rdb', sys.argv
Path(sys.argv[2]).write_text('fake redis snapshot')
""")
        self.processes = []
        self.addCleanup(self.stop_processes)

    def make_executable(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def stop_processes(self):
        for proc in self.processes:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate(timeout=5)

    def launch(self, command, job, seconds="0.1", exit_code="0", output="",
               async_exit=None, async_output="", source_exit=None):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                   TEST_EVENTS=str(self.events), TEST_JOB=job,
                   TEST_UPLOAD_SECONDS=seconds, TEST_UPLOAD_EXIT=exit_code,
                   TEST_UPLOAD_OUTPUT=output)
        if source_exit is not None:
            env.update(TEST_SOURCE=source_exit[0], TEST_SOURCE_EXIT=source_exit[1])
        if async_exit is not None:
            env.update(TEST_ASYNC_EXIT=async_exit, TEST_ASYNC_OUTPUT=async_output)
        proc = subprocess.Popen(command, env=env, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True)
        self.processes.append(proc)
        return proc

    def script(self, name, job, **kwargs):
        return self.launch(["bash", str(self.scripts / name)], job, **kwargs)

    def helper(self, job, duration, **kwargs):

        return self.launch([
            "bash", "-c",
            'set -euo pipefail; source "$1"; acquire_dropbox_lock "$2"; '
            'run_dropbox_upload "$3" source destination; touch "$4"',
            "test", str(self.scripts / "dropbox-common.sh"), str(self.lock),
            duration, str(self.root / f"{job}.stamp"),
        ], job, **kwargs)

    def recorded(self):
        if not self.events.exists():
            return []
        return [json.loads(line) for line in self.events.read_text().splitlines()]

    def wait_for_start(self, job):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if any(e["event"] == "start" and e["job"] == job for e in self.recorded()):
                return
            time.sleep(0.01)
        self.fail(f"{job} did not start")

    def finish(self, proc, expected=0):
        output = proc.communicate(timeout=6)[0]
        self.assertEqual(proc.returncode, expected, output)
        return output

    def test_real_scripts_serialize_and_preserve_versioning_and_budget(self):
        production = self.script("production-to-dropbox.sh", "production", seconds="0.4")
        self.wait_for_start("production")
        database = self.script("databases-to-dropbox.sh", "database")
        self.finish(production)
        self.finish(database)
        events = self.recorded()
        # Each job: an upload pass, then a check pass, both inside its turn on the lock.
        self.assertEqual([(e["job"], e["event"]) for e in events], [
            ("production", "start"), ("production", "end"),
            ("production", "start"), ("production", "end"),
            ("database", "start"), ("database", "end"),
            ("database", "start"), ("database", "end"),
        ])
        starts = events[::2]
        for index, event in enumerate(starts):
            args = event["args"]
            for flag, value in (("--bwlimit", "1M"), ("--transfers", "1"), ("--checkers", "2")):
                self.assertEqual(args[args.index(flag) + 1], value)
            self.assertIn("--no-update-modtime", args)
            archive = args[args.index("--backup-dir") + 1]
            self.assertTrue(archive.startswith("dropbox:farm/_archive/"))
            if index % 2 == 0:
                self.assertEqual(args[args.index("--dropbox-batch-mode") + 1], "async")
                self.assertEqual(args[args.index("--dropbox-batch-size") + 1], "100")
            else:
                self.assertNotIn("--dropbox-batch-mode", args)
            self.assertEqual(args[1:3], starts[index - index % 2]["args"][1:3])
        self.assertIn("--track-renames", starts[0]["args"])
        self.assertIn("--exclude-from", starts[0]["args"])
        self.assertIn("--track-renames", starts[1]["args"])
        db_args = starts[2]["args"]
        exclusions = [db_args[i + 1] for i, value in enumerate(db_args) if value == "--exclude"]
        self.assertEqual(exclusions, ['/.incomplete-*/**', '/.backup-archive-*', '/.backup.lock', '/backup_*/**'])
        self.assertTrue((self.root / "production.stamp").exists())
        self.assertTrue((self.root / "database.stamp").exists())

    def test_published_libraries_get_their_own_upload_once_the_folder_exists(self):
        self.finish(self.script("production-to-dropbox.sh", "production"))
        self.assertEqual(len([e for e in self.recorded() if e["event"] == "start"]), 2,
                         "no published libraries yet: only the production tree is uploaded")
        self.events.unlink()
        (self.root / "published" / "0123456789abcdef0123456789abcdef").mkdir(parents=True)
        (self.root / "published" / "0123456789abcdef0123456789abcdef" / "library.json").write_text("{}")
        self.finish(self.script("production-to-dropbox.sh", "production"))
        starts = [e["args"] for e in self.recorded() if e["event"] == "start"]
        self.assertEqual(len(starts), 4)
        for published in starts[2:]:
            self.assertEqual(published[1:3],
                             [str(self.root / "stage"), "dropbox:farm/published-libraries"])
            archive = published[published.index("--backup-dir") + 1]
            self.assertTrue(archive.startswith("dropbox:farm/_archive/"))
            self.assertTrue(archive.endswith("/_published-libraries"))
            self.assertIn("--track-renames", published)
        self.assertTrue((self.root / "stage" / "libraries" / "0123456789abcdef0123456789abcdef"
                         / "library.json").is_file(), "the upload sends the staged libraries")

    def test_a_libraries_upload_past_its_time_limit_waits_for_the_next_run(self):
        library = self.root / "published" / "0123456789abcdef0123456789abcdef"
        library.mkdir(parents=True)
        (library / "library.json").write_text('{"sounds": []}')
        stage = str(self.root / "stage")
        output = self.finish(self.script("production-to-dropbox.sh", "production",
                                         source_exit=(stage, "124")))
        self.assertIn("the next run continues it", output)
        self.assertFalse((self.root / "production.stamp").exists(), "the heartbeat waits")
        self.events.unlink()
        self.finish(self.script("production-to-dropbox.sh", "production",
                                source_exit=(stage, "2")), expected=2)
        self.finish(self.script("production-to-dropbox.sh", "production",
                                source_exit=(str(self.source), "124")), expected=124)

    def test_library_thumbnails_get_their_own_upload_once_the_folder_exists(self):
        self.finish(self.script("production-to-dropbox.sh", "production"))
        self.assertEqual(len([e for e in self.recorded() if e["event"] == "start"]), 2,
                         "no thumbnail folder yet: only the production tree is uploaded (two passes)")
        self.events.unlink()
        (self.root / "thumbnails").mkdir()
        (self.root / "thumbnails" / "ch-billy-0123456789ab-512.webp").write_text("fixture")
        self.finish(self.script("production-to-dropbox.sh", "production"))
        starts = [e["args"] for e in self.recorded() if e["event"] == "start"]
        self.assertEqual(len(starts), 4)
        for thumbnails in starts[2:]:
            self.assertEqual(thumbnails[1:3],
                             [str(self.root / "thumbnails"), "dropbox:farm/library-thumbnails"])
            archive = thumbnails[thumbnails.index("--backup-dir") + 1]
            self.assertTrue(archive.startswith("dropbox:farm/_archive/"))
            self.assertTrue(archive.endswith("/_library-thumbnails"))
            self.assertEqual(thumbnails[thumbnails.index("--bwlimit") + 1], "1M")
            self.assertNotIn("--exclude-from", thumbnails)

    def test_failed_upload_does_not_advance_either_success_stamp(self):
        for script, name in (("production-to-dropbox.sh", "production"),
                             ("databases-to-dropbox.sh", "database")):
            stamp = self.root / f"{name}.stamp"
            stamp.write_text("previous success")
            self.finish(self.script(script, name, exit_code="7"), expected=7)
            self.assertEqual(stamp.read_text(), "previous success")

    def test_temporary_errors_skip_without_failing_or_advancing_stamp(self):
        for script, name in (("production-to-dropbox.sh", "production"),
                             ("databases-to-dropbox.sh", "database")):
            stamp = self.root / f"{name}.stamp"
            stamp.write_text("previous success")
            output = self.finish(self.script(script, name, exit_code="1", output=TEMPORARY_LOG))
            self.assertIn("WARNING: Dropbox upload skipped 4 item(s)", output)
            self.assertIn("heartbeat not advanced", output)
            self.assertNotIn("sync complete", output)
            self.assertEqual(stamp.read_text(), "previous success")

    def test_temporary_skip_still_uploads_library_thumbnails(self):
        (self.root / "thumbnails").mkdir()
        self.finish(self.script("production-to-dropbox.sh", "production",
                                exit_code="1", output=TEMPORARY_LOG))
        self.assertEqual(len([e for e in self.recorded() if e["event"] == "start"]), 4)

    def test_unrecognised_or_non_server_errors_still_fail(self):
        stamp = self.root / "production.stamp"
        for exit_code, extra in (
            ("1", "2026/11/20 19:00:00 ERROR : a.blend: Failed to copy: insufficient_space\n"),
            ("1", "2026/11/20 19:00:00 ERROR : d: error reading destination directory: "
                  "<!DOCTYPE html>\n<h1>Error (404)</h1>\n"),
            ("7", ""),
            ("2", ""),
        ):
            with self.subTest(exit_code=exit_code, extra=extra):
                output = self.finish(self.script(
                    "production-to-dropbox.sh", "production",
                    exit_code=exit_code, output=TEMPORARY_LOG + extra), expected=int(exit_code))
                self.assertIn("ERROR: Dropbox upload failed", output)
                self.assertFalse(stamp.exists())

    def test_errors_without_any_rclone_error_lines_fail(self):
        self.finish(self.script("production-to-dropbox.sh", "production", exit_code="1",
                                output="2026/11/20 19:00:00 Failed to create file system\n"),
                    expected=1)

    def test_queue_wait_does_not_consume_upload_timeout(self):
        first = self.helper("first", "2s", seconds="0.5")
        self.wait_for_start("first")
        second = self.helper("second", "0.2s", seconds="0.03")
        self.finish(first)
        self.finish(second)
        self.assertTrue((self.root / "second.stamp").exists())

    def test_upload_timeout_fails_without_success_and_releases_lock(self):
        timed_out = self.helper("slow", "0.1s", seconds="3")
        self.finish(timed_out, expected=124)
        self.assertFalse((self.root / "slow.stamp").exists())
        self.assertEqual([e["job"] for e in self.recorded() if e["event"] == "start"], ["slow"],
                         "a timed-out upload pass is not followed by a check pass")
        self.finish(self.helper("next", "2s"))

    def test_the_check_pass_decides_after_upload_pass_errors(self):
        # 2026-11-28 shape: batch commits refused, then a clean confirming sync.
        refused = ("2026/11/28 06:41:09 ERROR : a.json: Failed to copy: upload failed: batch upload "
                   "failed: upload failed: too_many_write_operations\n")
        for script, name in (("production-to-dropbox.sh", "production"),
                             ("databases-to-dropbox.sh", "database")):
            with self.subTest(job=name):
                output = self.finish(self.script(script, name, async_exit="1", async_output=refused))
                self.assertIn("Upload pass ended with errors (exit 1); the check pass retries them", output)
                self.assertIn("Dropbox", output)
                self.assertTrue((self.root / f"{name}.stamp").exists())

    def test_a_fatal_upload_pass_fails_without_a_check_pass(self):
        output = self.finish(self.script("production-to-dropbox.sh", "production",
                                         async_exit="7"), expected=7)
        self.assertIn("ERROR: Dropbox upload failed (exit 7", output)
        self.assertEqual(len([e for e in self.recorded() if e["event"] == "start"]), 1)
        self.assertFalse((self.root / "production.stamp").exists())

    def test_check_pass_errors_still_use_the_skip_rules(self):
        stamp = self.root / "production.stamp"
        stamp.write_text("previous success")
        output = self.finish(self.script("production-to-dropbox.sh", "production",
                                         async_exit="0", exit_code="1", output=TEMPORARY_LOG))
        self.assertIn("WARNING: Dropbox upload skipped 4 item(s)", output)
        self.assertEqual(stamp.read_text(), "previous success")

    def test_surviving_upload_retains_lock_after_wrapper_is_killed(self):
        first = self.helper("first", "3s", seconds="0.6")
        self.wait_for_start("first")
        first.kill()
        second = self.helper("second", "2s")
        self.finish(second)
        self.finish(first, expected=-signal.SIGKILL)
        # The killed wrapper never starts its check pass; the surviving upload keeps the lock.
        self.assertEqual([(e["job"], e["event"]) for e in self.recorded()], [
            ("first", "start"), ("first", "end"),
            ("second", "start"), ("second", "end"),
            ("second", "start"), ("second", "end"),
        ])


if __name__ == "__main__":
    unittest.main()
