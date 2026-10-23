import json
import tempfile
import unittest
from pathlib import Path

from django.core.exceptions import ValidationError

from implementation import PlannerAPI


class PlannerAPITest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.api = PlannerAPI(Path(self.temp.name))

    def tearDown(self): self.temp.cleanup()
    def call(self, method, value): return json.loads(getattr(self.api, method)(json.dumps(value)))

    def test_full_lifecycle_and_persistence(self):
        alice = self.call("create_user", {"name": "alice", "display_name": "Alice"})["id"]
        bob = self.call("create_user", {"name": "bob", "display_name": "Bob"})["id"]
        self.assertEqual("Alice", json.loads(self.api.describe_user(json.dumps({"id": alice})))["description"])
        self.call("update_user", {"id": alice, "user": {"name": "alice", "display_name": "Alice A."}})
        self.assertEqual("Alice A.", json.loads(self.api.list_users())[0]["display_name"])
        team = self.call("create_team", {"name": "rocket", "description": "Launch", "admin": alice})["id"]
        self.call("add_users_to_team", {"id": team, "users": [bob]})
        self.assertEqual(2, len(json.loads(self.api.list_team_users(json.dumps({"id": team})))))
        self.assertEqual("rocket", json.loads(self.api.describe_team(json.dumps({"id": team})))["name"])
        self.call("update_team", {"id": team, "team": {"name": "rocket-2", "description": "Launch v2", "admin": alice}})
        self.assertEqual("rocket-2", json.loads(self.api.list_teams())[0]["name"])
        self.assertEqual("rocket-2", json.loads(self.api.get_user_teams(json.dumps({"id": bob})))[0]["name"])
        board = self.call("create_board", {"name": "v1", "description": "First", "team_id": team})["id"]
        self.assertEqual("v1", json.loads(self.api.list_boards(json.dumps({"id": team})))[0]["name"])
        task = self.call("add_task", {"board_id": board, "title": "Build", "description": "Ship it", "user_id": bob})["id"]
        self.call("update_task_status", {"id": task, "status": "COMPLETE"})
        self.call("close_board", {"id": board})
        self.assertEqual([], json.loads(self.api.list_boards(json.dumps({"id": team}))))
        self.assertTrue((Path(__file__).parent / "out" / json.loads(self.api.export_board(json.dumps({"id": board})))["out_file"]).exists())
        self.assertEqual("alice", json.loads(PlannerAPI(Path(self.temp.name)).list_users())[0]["name"])

    def test_validation_and_relationships(self):
        with self.assertRaises(ValidationError): self.api.create_user("not json")
        alice = self.call("create_user", {"name": "alice", "display_name": "A"})["id"]
        with self.assertRaises(ValidationError): self.call("create_user", {"name": "alice", "display_name": "Other"})
        team = self.call("create_team", {"name": "team", "description": "d", "admin": alice})["id"]
        board = self.call("create_board", {"name": "board", "description": "d", "team_id": team})["id"]
        with self.assertRaises(ValidationError): self.call("add_task", {"board_id": board, "title": "x", "description": "d", "user_id": "none"})
        self.call("close_board", {"id": board})
        with self.assertRaises(ValidationError): self.call("add_task", {"board_id": board, "title": "x", "description": "d", "user_id": alice})
        with self.assertRaises(ValidationError): self.call("remove_users_from_team", {"id": team, "users": [alice]})
        with self.assertRaises(ValidationError): self.call("update_user", {"id": alice, "user": {"name": "new", "display_name": "A"}})
        with self.assertRaises(ValidationError): self.call("update_task_status", {"id": "none", "status": "BAD"})

    def test_corrupt_file_recovers(self):
        self.api.store.root.mkdir(exist_ok=True)
        self.api.store.path.write_text("{bad", encoding="utf-8")
        self.assertEqual([], json.loads(self.api.list_users()))
        self.assertTrue(list(self.api.store.root.glob("factwise.json.corrupt.*")))

    def test_documented_boundaries_and_malformed_relationship_recovery(self):
        user = self.call("create_user", {"name": "n" * 64, "display_name": "d" * 64})["id"]
        with self.assertRaises(ValidationError): self.call("create_user", {"name": "too-long", "display_name": "d" * 65})
        team = self.call("create_team", {"name": "t" * 64, "description": "d" * 128, "admin": user})["id"]
        with self.assertRaises(ValidationError): self.call("create_team", {"name": "t" * 64, "description": "d", "admin": user})
        extra_users = [self.call("create_user", {"name": f"u{i}", "display_name": "d"})["id"] for i in range(51)]
        with self.assertRaises(ValidationError): self.call("add_users_to_team", {"id": team, "users": extra_users})
        self.call("add_users_to_team", {"id": team, "users": extra_users[:50]})
        self.assertEqual(51, len(json.loads(self.api.list_team_users(json.dumps({"id": team})))))
        board = self.call("create_board", {"name": "b" * 64, "description": "d" * 128, "team_id": team})["id"]
        with self.assertRaises(ValidationError): self.call("create_board", {"name": "b" * 64, "description": "d", "team_id": team})
        self.call("add_task", {"board_id": board, "title": "x" * 64, "description": "d" * 128, "user_id": user})
        with self.assertRaises(ValidationError): self.call("add_task", {"board_id": board, "title": "x" * 64, "description": "d", "user_id": user})
        outsider = extra_users[50]
        with self.assertRaises(ValidationError): self.call("add_task", {"board_id": board, "title": "outsider", "description": "d", "user_id": outsider})
        self.api.store.path.write_text(json.dumps({"users": {}, "teams": {"bad": {}}, "boards": {}, "tasks": {}}), encoding="utf-8")
        self.assertEqual([], json.loads(self.api.list_teams()))


if __name__ == "__main__": unittest.main()
