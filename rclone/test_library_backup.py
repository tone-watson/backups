"""The libraries backup holds each sound once, leaves production's to the production upload,
and restores from either."""

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import library_backup  # noqa: E402

ONE, TWO = "1" * 32, "2" * 32


class LibraryBackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.libraries = self.root / "libraries"
        self.production = self.root / "production"
        self.assets = self.root / "assets"
        self.stage = self.root / "stage"
        for folder in (self.libraries, self.production, self.assets):
            folder.mkdir()

    def original(self, folder, name, data):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def library(self, library_id, originals):
        folder = self.libraries / library_id
        (folder / "sounds").mkdir(parents=True)
        sounds = []
        for origin in originals:
            digest = hashlib.sha256(origin.read_bytes()).hexdigest()
            name = f"sounds/{digest[:12]}-{origin.stem}{origin.suffix}"
            os.link(origin, folder / name)
            sounds.append({"id": digest, "file": name, "origin": str(origin)})
        (folder / "library.json").write_text(json.dumps({"id": library_id, "sounds": sounds}))
        return sounds

    def staged(self):
        return sorted(str(p.relative_to(self.stage)) for p in self.stage.rglob("*") if p.is_file())

    def test_each_sound_once_and_production_left_to_its_own_upload(self):
        take = self.original(self.assets, "take.wav", b"a take")
        shot = self.original(self.production, "ep/shot.wav", b"a production sound")
        hidden = self.original(self.production, "ep/._mac.wav", b"a file production skips")
        [first, *_] = self.library(ONE, [take, shot, hidden])
        self.library(TWO, [take])
        counts = library_backup.stage(self.libraries, self.stage, self.production)
        self.assertEqual(counts["objects"], 2, "the take in two libraries is uploaded once")
        self.assertEqual(counts["in_production"], 1)
        digest = first["id"]
        self.assertIn(f"objects/{digest[:2]}/{digest}.wav", self.staged())
        hidden_id = hashlib.sha256(b"a file production skips").hexdigest()
        self.assertIn(f"objects/{hidden_id[:2]}/{hidden_id}.wav", self.staged(),
                      "a file the production upload excludes is kept here")
        self.assertIn(f"libraries/{ONE}/library.json", self.staged())
        staged = self.stage / f"objects/{digest[:2]}/{digest}.wav"
        self.assertTrue(os.path.samefile(staged, take), "staged as a hard link, not a copy")

    def test_a_production_original_replaced_since_is_kept(self):
        shot = self.original(self.production, "ep/shot.wav", b"the first version")
        [sound] = self.library(ONE, [shot])
        shot.unlink()
        shot.write_bytes(b"Syncthing replaced it")
        counts = library_backup.stage(self.libraries, self.stage, self.production)
        self.assertEqual((counts["objects"], counts["in_production"]), (1, 0))
        self.assertIn(f"objects/{sound['id'][:2]}/{sound['id']}.wav", self.staged())

    def test_restaging_drops_what_left_and_keeps_the_rest(self):
        take, other = self.original(self.assets, "a.wav", b"a"), self.original(self.assets, "b.wav", b"b")
        self.library(ONE, [take, other])
        library_backup.stage(self.libraries, self.stage, self.production)
        (self.stage / "objects" / "zz").mkdir()
        (self.stage / "objects" / "zz" / "stray.wav.linking").write_bytes(b"left by a crash")
        data = json.loads((self.libraries / ONE / "library.json").read_text())
        data["sounds"] = data["sounds"][:1]
        (self.libraries / ONE / "library.json").write_text(json.dumps(data))
        library_backup.stage(self.libraries, self.stage, self.production)
        self.assertEqual(len([p for p in self.staged() if p.startswith("objects/")]), 1)
        self.assertFalse((self.stage / "objects" / "zz").exists())
        self.assertEqual(json.loads((self.stage / f"libraries/{ONE}/library.json").read_text()), data)

    def test_the_api_lock_and_other_folders_are_not_libraries(self):
        (self.libraries / ".lock").write_text("")
        (self.libraries / "not-a-library").mkdir()
        (self.libraries / "not-a-library" / "library.json").write_text("{}")
        self.library(ONE, [])
        library_backup.stage(self.libraries, self.stage, self.production)
        self.assertEqual(self.staged(), [f"libraries/{ONE}/library.json"])

    def test_restore_puts_libraries_back_from_objects_and_production(self):
        take = self.original(self.assets, "take.wav", b"a take")
        shot = self.original(self.production, "ep/shot.wav", b"a production sound")
        gone = self.original(self.assets, "gone.wav", b"never uploaded")
        sounds = self.library(ONE, [take, shot, gone])
        library_backup.stage(self.libraries, self.stage, self.production)
        missing = self.stage / f"objects/{sounds[2]['id'][:2]}/{sounds[2]['id']}.wav"
        missing.unlink()
        restored = self.root / "restored"
        counts = library_backup.restore(self.stage, restored, self.production)
        self.assertEqual(counts["restored"], 2)
        self.assertEqual(counts["missing"], [f"{ONE}/{sounds[2]['file']}"])
        self.assertEqual((restored / ONE / sounds[0]["file"]).read_bytes(), b"a take")
        self.assertEqual((restored / ONE / sounds[1]["file"]).read_bytes(), b"a production sound")
        self.assertTrue((restored / ONE / "library.json").is_file())
        again = library_backup.restore(self.stage, restored, self.production)
        self.assertEqual((again["restored"], again["present"]), (0, 2), "never replaces a sound")


if __name__ == "__main__":
    unittest.main()
