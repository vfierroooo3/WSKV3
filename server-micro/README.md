# Projects Microservice

The **Projects** service for the APAD hardware-rental system. It lets users in a government agency
(City of Austin, City of Dallas, State of Texas) create projects, join and leave them, and delete them.
It also gives **price context** for budgeting: what Texas governments typically paid for an item, based
on public open-data spending records.

The same code runs two ways from one Docker image:

- **gRPC** (port 50051) for other course microservices, such as the frontend team's backend.
- **REST** (port 8000) for testing and interactive docs at `/docs`.

## Architecture

```mermaid
flowchart LR
    FE["Frontend team's backend"] -- gRPC --> P
    subgraph ours["Projects group"]
        P["Projects service<br/>gRPC + REST"]
        M[("MongoDB Atlas<br/>projects, members")]
        S[("Azure SQL<br/>staging tables, typed views")]
        ADF["Azure Data Factory<br/>3-day refresh"]
    end
    P --> M
    P -- read-only login --> S
    ADF --> S
    OD["Austin, Dallas, Texas<br/>open-data APIs"] --> ADF
    P -- gRPC --> HW["Hardware service"]
    P -- gRPC --> US["Users service"]
    P -- REST --> NV["Novu<br/>notifications"]
```

| Dependency | Used for |
|---|---|
| MongoDB Atlas | Projects and their members |
| Azure SQL (serverless) | Price data, loaded by the Data Factory pipeline into text staging tables and read through typed views (`vw_austin`, `vw_dallas`, `vw_texas`) |
| Hardware service (gRPC, TLS) | On delete: check nothing is checked out, then release the project's hardware reservations |
| Users service (gRPC, TLS) | Look up a username for notifications when the caller doesn't send one |
| Novu (REST) | In-app notification to a project's creator when someone joins or leaves. Novu only offers REST |

## Calls

Contract: [`protos/projects.proto`](protos/projects.proto) (package `projects.v1`, service `ProjectsService`).

| Call | gRPC method | REST endpoint |
|---|---|---|
| Create a project | `CreateProject` | `POST /projects/create_project` |
| Join a project | `JoinProject` | `POST /projects/join_project` |
| Leave a project | `LeaveProject` | `POST /projects/leave_project` |
| Search projects | `SearchProjects` | `POST /projects/search_project` |
| Project details | `GetProject` | `GET /projects/{projectId}?orgId=` |
| Delete a project (creator only) | `DeleteProject` | gRPC only |
| Typical unit price | `GetUnitPrice` | `POST /get_unit_price` |
| Typical department spend | `GetDepartmentSpend` | `POST /get_department_spend` |
| Budget check for a list of items | `GetBudgetContext` | `POST /get_budget_context` |

Errors use standard gRPC status codes (`INVALID_ARGUMENT`, `NOT_FOUND`, `ALREADY_EXISTS`,
`PERMISSION_DENIED`, `FAILED_PRECONDITION`, `UNAVAILABLE`), and REST returns the matching HTTP
codes. Request and response details are in the API contract (APAD Project API Spec v1.7).

## Live deployment

| | Address |
|---|---|
| gRPC | `projects-grpc-vf.canadacentral.azurecontainer.io:50051` (no TLS; server reflection and health checks on) |
| REST | `https://projects-api.jollypond-07d76cbc.northcentralus.azurecontainerapps.io` (docs at `/docs`) |
| Image | `vfprojects/projects-service:v10` on Docker Hub |

REST runs on Azure Container Apps. gRPC runs on Azure Container Instances because our subscription
only creates *express* Container Apps environments, which don't support HTTP/2.

The SQL database is serverless and pauses when idle, so the first price call after a quiet period
can take up to about a minute while it wakes up.

## Run locally

Requires Python 3.12 and, for the price calls, the Microsoft ODBC Driver 18 for SQL Server.

```bash
cd server-micro
pip install -r requirements.txt
python generate_protos.py       # generates code for every .proto in protos/
```

Create `server-micro/.env` (never commit it; it's in `.gitignore`) with the settings below, then:

```bash
fastapi dev main.py             # REST on http://localhost:8000/docs
python grpc_server.py           # gRPC on localhost:50051
```

Or run both servers with Docker Compose (`compose.yaml`):

```bash
docker compose up --build       # REST on :8000, gRPC on :50051, same image
docker compose down
```

## Tests

37 unit tests cover all nine gRPC calls (success and every error code) and the
delete rules. MongoDB, Azure SQL and the Hardware service are replaced with fakes,
so the tests need no `.env` and no network.

```bash
cd server-micro
pip install -r requirements.txt pytest
python -m pytest
```

Try gRPC with Postman (choose *Use server reflection*) or grpcurl:

```bash
grpcurl -plaintext localhost:50051 list
grpcurl -plaintext -d '{"category": "Microcomputers, Handheld, Laptop, and Notebook"}' \
    localhost:50051 projects.v1.ProjectsService/GetUnitPrice
```

## Settings

All come from environment variables (`.env` locally; Azure secrets in production).
Values marked secret are never committed.

| Variable | Required | Purpose |
|---|---|---|
| `MONGODB_URI` | yes (secret) | MongoDB Atlas connection string |
| `AZURE_SQL_SERVER`, `AZURE_SQL_DATABASE` | for price calls | Azure SQL server and database |
| `AZURE_SQL_USER`, `AZURE_SQL_PASSWORD` | for price calls (secret) | Read-only SQL login |
| `HARDWARE_API_URL` | for delete | Hardware service gRPC address, as `https://host` |
| `HARDWARE_API_USER`, `HARDWARE_API_KEY` | for delete (key secret) | Basic-auth credentials from the Hardware team |
| `USERS_API_KEY` | optional (secret) | Key from the Users team; without it, notifications show user IDs |
| `USERS_GRPC_ADDR` | optional | Users service address (defaults to the Users team's deployment) |
| `NOVU_SECRET_KEY` | optional (secret) | Novu key; without it, notifications are skipped |
| `NOVU_API_URL` | optional | Defaults to `https://api.novu.co` |
| `GRPC_PORT`, `GRPC_MAX_WORKERS` | optional | Default `50051` and `10` |
| `AUSTIN_VIEW` | optional | Defaults to `dbo.vw_austin` |

## Code layout

| File | What it does |
|---|---|
| `main.py` | REST API (FastAPI) |
| `grpc_server.py` | gRPC server: maps each RPC to the shared logic and to status codes |
| `services.py` | Shared project logic, used by both REST and gRPC |
| `database.py` | MongoDB connection |
| `azure_sql.py` | Azure SQL connection, with retries while the database wakes up |
| `unit_price.py`, `department_spend.py`, `budget_context.py` | Price-context queries |
| `data_as_of.py` | Time of the last verified data refresh, from the pipeline's load log |
| `hardware_client.py`, `users_client.py` | gRPC clients for the Hardware and Users services |
| `notifications.py` | Novu notifications (never block or fail a request) |
| `protos/` | `projects.proto` (ours), plus `hardware.proto` and `users.proto` (the other teams') |
| `generate_protos.py` | Generates the Python gRPC code; also run by the Dockerfile |

## Design notes

- **One image, two servers.** REST and gRPC call the same functions in `services.py`, so they can't
  drift apart.
- **Contract changes are additive.** We only add fields to `projects.proto` and never renumber or
  remove them, so other teams' generated clients keep working.
- **Notifications never break requests.** If Novu or the Users service is down, the join or leave
  still succeeds.
- **Safe delete.** Only the creator can delete. Delete is refused while hardware is checked out,
  reservations are released before the project is removed, and if any Hardware call fails the
  project is kept so the caller can retry.
- **Price data boundary.** The API reads only the typed views, through a read-only login. The data
  pipeline owns the tables and loads into separate load tables, swapping data in only after row counts
  match, so a failed refresh never leaves partial data.

## Team

Projects group: Valentina Fierro, Ting-Yu Wei, Sai Parameshwar, Ranya El-Shinawy.

## Repository layout

| Folder | What it is |
| --- | --- |
| `server-micro/` | The Projects microservice: this README, the code that runs in Azure, and its tests |
| `server/` | The original Flask monolith, kept for reference as the starting point of the decomposition |
| `client/` | The original React frontend for that monolith, kept for reference; the live frontend is the frontend team's |
