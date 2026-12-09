"""Grok Bot passports from synthetic bot folders, against Forkit Core's real registry in a temp folder."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from grok_bot_passports import create_grok_bot_passports, main
from repo_passports import list_passports


class GrokBotPassportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.agents, self.registry = root / "agents", root / "registry"
        self.make_bot("bot-alpha-0001", {"name": "Alpha", "description": "PRIVATE-DESCRIPTION"})
        self.make_bot("bot-beta-0002", {"name": "Beta"}, group=True)

    def tearDown(self):
        self._tmp.cleanup()

    def make_bot(self, agent_id, profile, group=False):
        folder = self.agents / agent_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "profile.json").write_text(json.dumps(profile))
        if group:
            (folder / "group.json").write_text("{}")

    def create(self):
        return create_grok_bot_passports(self.registry, self.agents, "Jane")

    def listed(self, agents_dir=None):
        return {p["agent_id"]: p for p in list_passports(self.registry, grok_bot_agents_dir=agents_dir)["passports"]
                if p["kind"] == "grok-bot"}

    def test_creates_one_verified_passport_per_bot_without_profile_text_or_paths(self):
        stats = self.create()
        self.assertEqual((stats["found"], stats["created"], stats["verified"], stats["failed"]), (2, 2, 2, []))
        bots = self.listed(self.agents)
        self.assertEqual(sorted(bots), ["bot-alpha-0001", "bot-beta-0002"])
        alpha = bots["bot-alpha-0001"]
        self.assertEqual((alpha["version"], alpha["creator"], alpha["display_name"], alpha["group_chat"]),
                         ("1.0.0", "Jane", "Alpha", False))
        self.assertTrue(bots["bot-beta-0002"]["group_chat"])
        self.assertEqual(alpha["bot_profile"], "unchanged")
        self.assertEqual(alpha["record"], "intact")
        stored = "".join(path.read_text() for path in self.registry.rglob("*.json"))
        self.assertNotIn("PRIVATE-DESCRIPTION", stored)
        self.assertNotIn(str(self.agents), stored)

    def test_running_again_is_idempotent(self):
        self.create()
        again = self.create()
        self.assertEqual((again["created"], again["unchanged"]), (0, 2))
        self.assertEqual(len(self.listed()), 2)

    def test_a_changed_profile_is_flagged_and_gets_the_next_version_with_lineage(self):
        self.create()
        self.make_bot("bot-alpha-0001", {"name": "Alpha", "description": "edited"})
        self.assertEqual(self.listed(self.agents)["bot-alpha-0001"]["bot_profile"], "changed")
        self.assertEqual(self.create()["created"], 1)
        versions = [p for p in list_passports(self.registry, grok_bot_agents_dir=self.agents)["passports"]
                    if p.get("agent_id") == "bot-alpha-0001"]
        newest = max(versions, key=lambda p: p["version"])
        oldest = min(versions, key=lambda p: p["version"])
        self.assertEqual((newest["version"], newest["parent"], newest["bot_profile"]), ("1.1.0", oldest["id"], "unchanged"))
        self.assertEqual(oldest["bot_profile"], "changed")

    def test_a_removed_bot_is_reported_missing_and_no_directory_means_not_checked(self):
        self.create()
        (self.agents / "bot-alpha-0001" / "profile.json").unlink()
        self.assertEqual(self.listed(self.agents)["bot-alpha-0001"]["bot_profile"], "missing")
        self.assertEqual({p["bot_profile"] for p in self.listed().values()}, {"unchecked"})

    def test_unreadable_profiles_and_odd_folder_names_are_skipped(self):
        (self.agents / "bad").mkdir()
        (self.agents / "bad" / "profile.json").write_text("not json")
        (self.agents / "_hidden").mkdir()
        (self.agents / "_hidden" / "profile.json").write_text("{}")
        stats = self.create()
        self.assertEqual((stats["found"], stats["created"]), (2, 2))
        self.assertEqual(sorted(skip["agent_id"] for skip in stats["skipped"]), ["_hidden", "bad"])

    def test_command_line_requires_an_agents_directory(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            main(["--registry-root", str(self.registry)])
        with contextlib.redirect_stdout(io.StringIO()):
            code = main(["--agents-dir", str(self.agents), "--creator", "Jane",
                               "--registry-root", str(self.registry)])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
