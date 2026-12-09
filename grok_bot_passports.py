"""Forkit Core agent passports for Grok Bots, one per bot folder.

Opt-in helper, run by hand:

    python grok_bot_passports.py --agents-dir /path/to/agents --creator "Jane"

`--agents-dir` is a folder with one subfolder per bot, each holding a `profile.json`. The files are only read.
Nothing is uploaded, and no path is stored in the passport: only the bot's folder name (its id), its display
name and whether it is a group chat (`group.json` next to the profile). The fingerprint is the SHA-256 of the
bytes of `profile.json`.

Running it again is safe. An unchanged profile maps to the same Core ID and is skipped. A changed profile gets
the next minor version (1.0.0, then 1.1.0) with `parent_agent_id` pointing at the previous one.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import re
import sys
from pathlib import Path

from forkit.schemas import AgentPassport

from repo_passports import GROK_BOT_SOURCE, _registry, next_version, provider_model, scoped_name, version_key

BOT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
MAX_DISPLAY_NAME = 80


def _existing(registry, agent_id: str) -> list[dict]:
    found = []
    for row in registry.list(passport_type="agent"):
        passport = registry.get_agent(row["id"])
        if passport is None:
            continue
        data = passport.to_dict()
        context = (data.get("metadata") or {}).get("context") or {}
        if context.get("source") == GROK_BOT_SOURCE and context.get("agent_id") == agent_id:
            found.append(data)
    return found


def create_grok_bot_passports(registry_root: Path, agents_dir: Path, creator: str) -> dict:
    """Create or refresh one passport per bot. Returns counts and the bots that were skipped or failed."""
    registry = _registry(registry_root)
    model = provider_model(registry, "xai")
    stats = {"found": 0, "created": 0, "unchanged": 0, "verified": 0, "skipped": [], "failed": []}
    for profile_path in sorted(Path(agents_dir).glob("*/profile.json")):
        agent_id = profile_path.parent.name
        if not BOT_ID.fullmatch(agent_id):
            stats["skipped"].append({"agent_id": agent_id, "reason": "unsupported folder name"})
            continue
        raw = profile_path.read_bytes()
        try:
            profile = json.loads(raw)
        except ValueError:
            profile = None
        if not isinstance(profile, dict):
            stats["skipped"].append({"agent_id": agent_id, "reason": "profile.json is not a JSON object"})
            continue
        stats["found"] += 1
        name = " ".join(str(profile.get("name") or "").split())[:MAX_DISPLAY_NAME] or agent_id
        is_group = (profile_path.parent / "group.json").exists()
        digest = hashlib.sha256(raw).hexdigest()

        prior = _existing(registry, agent_id)
        match = next((data for data in prior if data.get("artifact_hash") == digest), None)
        if match:
            stats["unchanged"] += 1
            passport_id = match["id"]
        else:
            latest = max(prior, key=lambda data: version_key(data["version"]) or (0,), default=None)
            passport = AgentPassport(
                name=scoped_name(f"grok-bot/{agent_id[:8]}", (GROK_BOT_SOURCE, agent_id)),
                version=next_version(latest["version"]) if latest else "1.0.0",
                creator={"name": creator, "organization": None}, model_id=model.id,
                task_type="personal-assistant", architecture="Tool-Use", role="assistant",
                artifact_hash=digest, parent_agent_id=latest["id"] if latest else None,
                deployment_env="Grok Bot", status="active",
                description="Grok Bot group chat" if is_group else "Grok Bot",
                metadata={"context": {
                    "source": GROK_BOT_SOURCE, "display_name": name, "agent_id": agent_id,
                    "framework": "Grok Bot", "group_chat": is_group, "fingerprinted": ["profile.json"],
                }},
            )
            if registry.get_agent(passport.id) is None:
                registry.register_agent(passport)
            stats["created"] += 1
            passport_id = passport.id
        check = registry.verify_passport(passport_id)
        if check.get("valid"):
            stats["verified"] += 1
        else:
            stats["failed"].append({"agent_id": agent_id, "reason": check.get("reason", "invalid")})
    return stats


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agents-dir", type=Path, required=True,
                        help="Folder with one subfolder per Grok Bot, each with a profile.json (read only).")
    parser.add_argument("--creator", default=getpass.getuser(), help="Who vouches for the passports.")
    parser.add_argument("--registry-root", type=Path, default=Path.home() / ".forkit" / "footprints")
    options = parser.parse_args(argv)
    agents_dir = options.agents_dir.expanduser().resolve()
    if not agents_dir.is_dir():
        parser.error("--agents-dir is not a folder")
    stats = create_grok_bot_passports(options.registry_root.expanduser().resolve(), agents_dir, options.creator)
    print(json.dumps(stats, indent=2))
    return 1 if stats["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
