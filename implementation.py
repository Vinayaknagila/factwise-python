"""File-backed implementations of the Factwise planner interfaces.

The public methods deliberately accept and return JSON strings so this module can
be used directly by the assessment harness, without a running HTTP server.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone as django_timezone

from project_board_base import ProjectBoardBase
from team_base import TeamBase
from user_base import UserBase


if not settings.configured:
    settings.configure(USE_TZ=True, TIME_ZONE="UTC", SECRET_KEY="factwise-local")


class FileStore:
    """A tiny atomic JSON store shared by all API implementations."""

    _lock = threading.RLock()
    _default = {"users": {}, "teams": {}, "boards": {}, "tasks": {}}

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path(__file__).resolve().parent / "db"
        self.path = self.root / "factwise.json"

    @classmethod
    def _valid(cls, payload: Any) -> bool:
        """Reject structurally damaged persisted state before an API can expose it."""
        if not isinstance(payload, dict) or any(not isinstance(payload.get(k), dict) for k in cls._default):
            return False
        users, teams, boards, tasks = (payload[key] for key in cls._default)
        if any(not isinstance(key, str) or not isinstance(value, dict) or not all(
            isinstance(value.get(field), str) for field in ("name", "display_name", "creation_time")
        ) for key, value in users.items()):
            return False
        if any(not isinstance(key, str) or not isinstance(value, dict) or not all(
            isinstance(value.get(field), str) for field in ("name", "description", "admin", "creation_time")
        ) or not isinstance(value.get("users"), list) or value["admin"] not in users
           or any(not isinstance(user_id, str) or user_id not in users for user_id in value["users"])
           for key, value in teams.items()):
            return False
        if any(not isinstance(key, str) or not isinstance(value, dict) or not all(
            isinstance(value.get(field), str) for field in ("name", "description", "team_id", "creation_time", "status")
        ) or value["team_id"] not in teams or value["status"] not in {"OPEN", "CLOSED"}
           or value.get("end_time") is not None and not isinstance(value["end_time"], str)
           for key, value in boards.items()):
            return False
        return not any(not isinstance(key, str) or not isinstance(value, dict) or not all(
            isinstance(value.get(field), str) for field in ("board_id", "title", "description", "user_id", "creation_time", "status")
        ) or value["board_id"] not in boards or value["user_id"] not in users
           or value["status"] not in {"OPEN", "IN_PROGRESS", "COMPLETE"}
           for key, value in tasks.items())

    def read(self) -> Dict[str, Dict[str, Any]]:
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            return {key: {} for key in self._default}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if not self._valid(payload):
                raise ValueError("invalid store shape")
            return payload
        except (OSError, ValueError, json.JSONDecodeError):
            # Preserve evidence of bad storage and let the API recover cleanly.
            backup = self.path.with_name(f"factwise.json.corrupt.{datetime.now().strftime('%Y%m%d%H%M%S%f')}")
            try:
                shutil.move(str(self.path), str(backup))
            except OSError:
                pass
            return {key: {} for key in self._default}

    def write(self, data: Dict[str, Dict[str, Any]]) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, self.path)


class PlannerAPI(UserBase, TeamBase, ProjectBoardBase):
    """Complete concrete API.  Separate alias classes below support focused use."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.store = FileStore(Path(db_path) if db_path else None)

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, separators=(",", ":"), sort_keys=True)

    @staticmethod
    def _request(request: str) -> Dict[str, Any]:
        if not isinstance(request, str):
            raise ValidationError("request must be a JSON string")
        try:
            data = json.loads(request)
        except json.JSONDecodeError as error:
            raise ValidationError("invalid JSON request") from error
        if not isinstance(data, dict):
            raise ValidationError("request must be a JSON object")
        return data

    @staticmethod
    def _text(data: Dict[str, Any], field: str, maximum: int, required: bool = True) -> str | None:
        value = data.get(field)
        if value is None and not required:
            return None
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise ValidationError(f"{field} must be a non-empty string of at most {maximum} characters")
        return value

    @staticmethod
    def _id(data: Dict[str, Any], field: str = "id") -> str:
        value = data.get(field)
        if not isinstance(value, str) or not value:
            raise ValidationError(f"{field} is required")
        return value

    @staticmethod
    def _now() -> str:
        return django_timezone.now().astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _new_id() -> str:
        return str(uuid.uuid4())

    @staticmethod
    def _entity(data: Dict[str, Any], collection: str, entity_id: str, label: str) -> Dict[str, Any]:
        try:
            return data[collection][entity_id]
        except KeyError as error:
            raise ValidationError(f"unknown {label} id") from error

    # Users
    def create_user(self, request: str) -> str:
        body = self._request(request)
        name, display_name = self._text(body, "name", 64), self._text(body, "display_name", 64)
        with self.store._lock:
            data = self.store.read()
            if any(user["name"] == name for user in data["users"].values()):
                raise ValidationError("user name must be unique")
            user_id = self._new_id()
            data["users"][user_id] = {"name": name, "display_name": display_name, "creation_time": self._now()}
            self.store.write(data)
        return self._json({"id": user_id})

    def list_users(self) -> str:
        with self.store._lock:
            users = self.store.read()["users"]
            result = [{"name": u["name"], "display_name": u["display_name"], "creation_time": u["creation_time"]} for u in users.values()]
        return self._json(sorted(result, key=lambda item: (item["creation_time"], item["name"])))

    def describe_user(self, request: str) -> str:
        with self.store._lock:
            user = self._entity(self.store.read(), "users", self._id(self._request(request)), "user")
        return self._json({"name": user["name"], "description": user["display_name"], "creation_time": user["creation_time"]})

    def update_user(self, request: str) -> str:
        body, user_id = self._request(request), None
        user_id = self._id(body)
        update = body.get("user")
        if not isinstance(update, dict):
            raise ValidationError("user must be an object")
        display_name = self._text(update, "display_name", 128)
        with self.store._lock:
            data = self.store.read(); user = self._entity(data, "users", user_id, "user")
            if "name" in update and update["name"] != user["name"]:
                raise ValidationError("user name cannot be updated")
            user["display_name"] = display_name
            self.store.write(data)
        return self._json({})

    def get_user_teams(self, request: str) -> str:
        user_id = self._id(self._request(request))
        with self.store._lock:
            data = self.store.read(); self._entity(data, "users", user_id, "user")
            result = [{"name": t["name"], "description": t["description"], "creation_time": t["creation_time"]} for t in data["teams"].values() if user_id in t["users"]]
        return self._json(sorted(result, key=lambda item: (item["creation_time"], item["name"])))

    # Teams
    def create_team(self, request: str) -> str:
        body = self._request(request); name = self._text(body, "name", 64); description = self._text(body, "description", 128); admin = self._id(body, "admin")
        with self.store._lock:
            data = self.store.read(); self._entity(data, "users", admin, "user")
            if any(team["name"] == name for team in data["teams"].values()): raise ValidationError("team name must be unique")
            team_id = self._new_id(); data["teams"][team_id] = {"name": name, "description": description, "admin": admin, "users": [admin], "creation_time": self._now()}; self.store.write(data)
        return self._json({"id": team_id})

    def list_teams(self) -> str:
        with self.store._lock:
            result = [{key: t[key] for key in ("name", "description", "creation_time", "admin")} for t in self.store.read()["teams"].values()]
        return self._json(sorted(result, key=lambda item: (item["creation_time"], item["name"])))

    def describe_team(self, request: str) -> str:
        with self.store._lock: team = self._entity(self.store.read(), "teams", self._id(self._request(request)), "team")
        return self._json({key: team[key] for key in ("name", "description", "creation_time", "admin")})

    def update_team(self, request: str) -> str:
        body = self._request(request); team_id = self._id(body); update = body.get("team")
        if not isinstance(update, dict): raise ValidationError("team must be an object")
        name, description, admin = self._text(update, "name", 64), self._text(update, "description", 128), self._id(update, "admin")
        with self.store._lock:
            data = self.store.read(); team = self._entity(data, "teams", team_id, "team"); self._entity(data, "users", admin, "user")
            if any(key != team_id and value["name"] == name for key, value in data["teams"].items()): raise ValidationError("team name must be unique")
            team.update(name=name, description=description, admin=admin)
            if admin not in team["users"]: team["users"].append(admin)
            self.store.write(data)
        return self._json({})

    def add_users_to_team(self, request: str) -> str:
        body = self._request(request); team_id = self._id(body); users = body.get("users")
        if not isinstance(users, list) or len(users) > 50 or any(not isinstance(item, str) or not item for item in users): raise ValidationError("users must be a list of at most 50 user ids")
        with self.store._lock:
            data = self.store.read(); team = self._entity(data, "teams", team_id, "team")
            for user_id in users: self._entity(data, "users", user_id, "user")
            for user_id in users:
                if user_id not in team["users"]: team["users"].append(user_id)
            self.store.write(data)
        return self._json({})

    def remove_users_from_team(self, request: str) -> str:
        body = self._request(request); team_id = self._id(body); users = body.get("users")
        if not isinstance(users, list) or len(users) > 50 or any(not isinstance(item, str) or not item for item in users): raise ValidationError("users must be a list of at most 50 user ids")
        with self.store._lock:
            data = self.store.read(); team = self._entity(data, "teams", team_id, "team")
            if team["admin"] in users: raise ValidationError("cannot remove the team admin")
            if any(user_id not in team["users"] for user_id in users): raise ValidationError("user is not a team member")
            team["users"] = [user_id for user_id in team["users"] if user_id not in users]; self.store.write(data)
        return self._json({})

    def list_team_users(self, request: str) -> str:
        with self.store._lock:
            data = self.store.read(); team = self._entity(data, "teams", self._id(self._request(request)), "team")
            result = [{"id": uid, "name": data["users"][uid]["name"], "display_name": data["users"][uid]["display_name"]} for uid in team["users"]]
        return self._json(result)

    # Boards and tasks
    def create_board(self, request: str) -> str:
        body = self._request(request); name = self._text(body, "name", 64); description = self._text(body, "description", 128); team_id = self._id(body, "team_id")
        with self.store._lock:
            data = self.store.read(); self._entity(data, "teams", team_id, "team")
            if any(board["team_id"] == team_id and board["name"] == name for board in data["boards"].values()): raise ValidationError("board name must be unique for a team")
            board_id = self._new_id(); data["boards"][board_id] = {"name": name, "description": description, "team_id": team_id, "creation_time": self._now(), "status": "OPEN", "end_time": None}; self.store.write(data)
        return self._json({"id": board_id})

    def close_board(self, request: str) -> str:
        board_id = self._id(self._request(request))
        with self.store._lock:
            data = self.store.read(); board = self._entity(data, "boards", board_id, "board")
            if board["status"] != "OPEN": raise ValidationError("board is already closed")
            if any(task["board_id"] == board_id and task["status"] != "COMPLETE" for task in data["tasks"].values()): raise ValidationError("all board tasks must be complete")
            board["status"] = "CLOSED"; board["end_time"] = self._now(); self.store.write(data)
        return self._json({})

    def add_task(self, request: str) -> str:
        body = self._request(request); title = self._text(body, "title", 64); description = self._text(body, "description", 128); user_id = self._id(body, "user_id"); board_id = self._id(body, "board_id")
        with self.store._lock:
            data = self.store.read(); board = self._entity(data, "boards", board_id, "board"); self._entity(data, "users", user_id, "user")
            if board["status"] != "OPEN": raise ValidationError("cannot add a task to a closed board")
            if user_id not in data["teams"][board["team_id"]]["users"]: raise ValidationError("task user must belong to the board team")
            if any(task["board_id"] == board_id and task["title"] == title for task in data["tasks"].values()): raise ValidationError("task title must be unique for a board")
            task_id = self._new_id(); data["tasks"][task_id] = {"board_id": board_id, "title": title, "description": description, "user_id": user_id, "creation_time": self._now(), "status": "OPEN"}; self.store.write(data)
        return self._json({"id": task_id})

    def update_task_status(self, request: str) -> str:
        body = self._request(request); task_id = self._id(body); status = body.get("status")
        if status not in {"OPEN", "IN_PROGRESS", "COMPLETE"}: raise ValidationError("invalid task status")
        with self.store._lock:
            data = self.store.read(); task = self._entity(data, "tasks", task_id, "task"); board = self._entity(data, "boards", task["board_id"], "board")
            if board["status"] != "OPEN": raise ValidationError("cannot update a task on a closed board")
            task["status"] = status; self.store.write(data)
        return self._json({})

    def list_boards(self, request: str) -> str:
        team_id = self._id(self._request(request))
        with self.store._lock:
            data = self.store.read(); self._entity(data, "teams", team_id, "team")
            result = [{"id": bid, "name": board["name"]} for bid, board in data["boards"].items() if board["team_id"] == team_id and board["status"] == "OPEN"]
        return self._json(sorted(result, key=lambda item: item["name"]))

    def export_board(self, request: str) -> str:
        board_id = self._id(self._request(request))
        with self.store._lock:
            data = self.store.read(); board = self._entity(data, "boards", board_id, "board")
            tasks = [(task_id, task) for task_id, task in data["tasks"].items() if task["board_id"] == board_id]
            team = self._entity(data, "teams", board["team_id"], "team")
        out = Path(__file__).resolve().parent / "out"; out.mkdir(exist_ok=True)
        filename = f"board_{board_id}.txt"
        lines = [f"{board['name']} ({board['status']})", "=" * 60, board["description"], f"Team: {team['name']}", f"Created: {board['creation_time']}"]
        if board["end_time"]: lines.append(f"Closed: {board['end_time']}")
        lines.extend(["", "TASKS"])
        for task_id, task in sorted(tasks, key=lambda item: item[1]["title"]):
            user = data["users"].get(task["user_id"], {"name": "Unknown"})
            lines.extend([f"[{task['status']}] {task['title']} — {user['name']}", f"  {task['description']}", f"  id: {task_id}"])
        (out / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return self._json({"out_file": filename})


class UserAPI(PlannerAPI):
    pass


class TeamAPI(PlannerAPI):
    pass


class ProjectBoardAPI(PlannerAPI):
    pass


# Short conventional names are retained for callers that construct one API area.
User = UserAPI
Team = TeamAPI
ProjectBoard = ProjectBoardAPI
