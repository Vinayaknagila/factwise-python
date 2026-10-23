"""Run a repeatable console demonstration of the Factwise planner APIs."""

import json
import tempfile
from pathlib import Path

from django.core.exceptions import ValidationError

from implementation import PlannerAPI


def call(api: PlannerAPI, method: str, request: dict) -> dict | list | None:
    """Print the JSON boundary of one API call and return decoded success data."""
    encoded = json.dumps(request)
    print(f"\n{method}")
    print("  input: ", json.dumps(request, indent=2))
    try:
        response = getattr(api, method)(encoded)
    except ValidationError as error:
        print("  validation error:", json.dumps(error.messages))
        return None
    print("  output:", json.dumps(json.loads(response), indent=2))
    return json.loads(response)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="factwise-demo-") as store:
        api = PlannerAPI(Path(store))

        alice = call(api, "create_user", {"name": "alice", "display_name": "Alice"})["id"]
        bob = call(api, "create_user", {"name": "bob", "display_name": "Bob"})["id"]
        call(api, "create_user", {"name": "alice", "display_name": "Duplicate Alice"})

        team = call(api, "create_team", {"name": "launch", "description": "Launch planning", "admin": alice})["id"]
        call(api, "add_users_to_team", {"id": team, "users": [bob]})
        call(api, "list_team_users", {"id": team})

        board = call(api, "create_board", {"name": "v1", "description": "First delivery", "team_id": team})["id"]
        task = call(api, "add_task", {"board_id": board, "title": "Build release", "description": "Prepare release artifacts", "user_id": bob})["id"]
        call(api, "close_board", {"id": board})
        call(api, "update_task_status", {"id": task, "status": "IN_PROGRESS"})
        call(api, "update_task_status", {"id": task, "status": "COMPLETE"})
        call(api, "close_board", {"id": board})
        call(api, "export_board", {"id": board})

    print("\nDemo complete. Its temporary database has been removed.")


if __name__ == "__main__":
    main()
