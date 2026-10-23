# Factwise Team Planner

## Overview

A Django-backed Python API for managing users, teams, project boards,
and tasks. It implements the supplied base interfaces and stores
application data in local JSON files.

## Features

-   User creation and description
-   Team creation, membership, and administrator management
-   Project board and task management
-   Input and state validation using Django's `ValidationError`
-   Local JSON persistence with atomic writes and recovery from
    malformed storage
-   Board data exports

## Setup and Run

Requires Python 3. From the project directory, run:

``` powershell
python -m pip install -r requirements.txt
python -m unittest -v
python demo.py
```

The test suite checks core workflows, validation, limits, relationships,
persistence, and corrupted-storage recovery. The demo prints sample JSON
requests, responses, and validation errors. It uses a temporary data
store and does not modify the project's `db/` directory.

## Design

-   **Clear interfaces:** Concrete API classes implement the supplied
    base classes.
-   **Simple persistence:** JSON files meet the local file-storage
    requirement without a separate database server.
-   **Reliable writes:** Data is written atomically to reduce the risk
    of partial updates.
-   **Identifiers and timestamps:** UUID4 identifiers and UTC ISO-8601
    timestamps are used.
-   **Validation:** Invalid inputs and invalid application states raise
    Django validation exceptions.

Persistent data is stored in `db/factwise.json`. If stored data is
malformed, it is moved aside with a `.corrupt.<timestamp>` suffix and a
fresh store is initialized. Board exports are written to `out/`.

## Assumptions

-   `add_task` requires `board_id` to associate a task with its board;
    the supplied task docstring does not explicitly list this field.
-   `describe_user` returns the user's `display_name` as `description`,
    because user creation does not accept a separate description.
-   A team's creating/administrator user is automatically a member. The
    administrator cannot be removed; changing the administrator adds the
    replacement as a member.
-   Tasks must be assigned to members of the board's team, and closed
    boards cannot be modified.
-   Successful mutation APIs return `{}` because the specification does
    not define their response bodies.
-   Timestamps are generated in UTC because caller-controlled timestamp
    behavior is not specified.

## Submission Archive

Create the ZIP from the project directory. This command includes the
source, base interfaces, tests, demo, dependencies, and documentation
while excluding persisted data, generated exports, and virtual
environments:

``` powershell
Compress-Archive -Path __init__.py,ProblemStatement.md,user_base.py,team_base.py,project_board_base.py,implementation.py,tests.py,demo.py,requirements.txt,README.md -DestinationPath factwise-submission.zip -Force
```

## Technologies

Python · Django · JSON · `unittest`
