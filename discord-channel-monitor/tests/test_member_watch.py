import unittest

from discord_listener import DiscordGatewayClient
from member_watch import active_watches, match_watch, normalize_watches

WATCHES = [
    {"guild_id": "111", "members": "42, alice", "channel_id": ""},
    {"guild_id": "222", "members": "Bob Display", "channel_id": "900"},
    {"guild_id": "", "members": "", "channel_id": ""},
]


def msg(guild="111", channel="500", author_id="1", username="x", global_name=None):
    return {"id": "1", "guild_id": guild, "channel_id": channel,
            "author": {"id": author_id, "username": username, "global_name": global_name}}


class TestMemberWatch(unittest.TestCase):
    def test_defaults_to_eight_slots(self):
        self.assertEqual(len(normalize_watches(None)), 8)
        self.assertEqual(len(normalize_watches(None, 3)), 3)
        self.assertEqual(len(normalize_watches([{"guild_id": "1"}] * 10)), 10)
        self.assertEqual(len(active_watches(WATCHES)), 2)

    def test_matches_by_id_username_or_global_name(self):
        self.assertEqual(match_watch(msg(author_id="42"), WATCHES), 0)
        self.assertEqual(match_watch(msg(username="ALICE"), WATCHES), 0)
        self.assertEqual(match_watch(msg("222", "900", global_name="bob display"), WATCHES), 1)

    def test_server_and_optional_channel_must_match(self):
        self.assertEqual(match_watch(msg(guild="999", author_id="42"), WATCHES), -1)
        self.assertEqual(match_watch(msg("222", "901", global_name="Bob Display"), WATCHES), -1)
        self.assertEqual(match_watch(msg(author_id="7"), WATCHES), -1)

    def test_gateway_forwards_channel_or_member_matches_only(self):
        client = DiscordGatewayClient("t", ["123"], lambda m: None,
                                      message_filter=lambda m: match_watch(m, WATCHES) >= 0)
        self.assertTrue(client.wants_message({"channel_id": "123"}))
        self.assertTrue(client.wants_message(msg(author_id="42")))
        self.assertFalse(client.wants_message(msg(author_id="7")))
        member_only = DiscordGatewayClient("t", [], lambda m: None,
                                           message_filter=lambda m: match_watch(m, WATCHES) >= 0)
        self.assertFalse(member_only.wants_message(msg(author_id="7")))
        self.assertTrue(DiscordGatewayClient("t", [], lambda m: None).wants_message({"channel_id": "5"}))


if __name__ == "__main__":
    unittest.main()
