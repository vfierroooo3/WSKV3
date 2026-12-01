# Projects Microservice

The Projects microservice supports project management and budget planning for the Hardware-as-a-Service application.

It exposes a gRPC API, stores project information in MongoDB Atlas, and integrates with the Hardware and Users services.

## Repository Structure

- `server-micro/`: Current Projects microservice.
- `server/`: Original monolithic backend, retained for reference.

Key files in `server-micro/`:

| File | Purpose |
|---|---|
| `grpc_server.py` | gRPC server and request handlers |
| `services.py` | Shared project business logic |
| `database.py` | MongoDB connection |
| `hardware_client.py` | Hardware service integration |
| `users_client.py` | Users service integration |
| `notifications.py` | Novu notifications |
| `azure_sql.py` | Azure SQL connection |
| `unit_price.py` | Unit price queries |
| `department_spend.py` | Department spending queries |
| `budget_context.py` | Budget estimates |
| `generate_protos.py` | Generates Python code from protobuf contracts |
| `protos/` | Projects, Hardware, and Users protobuf contracts |
| `Dockerfile` | Container build configuration |
| `requirements.txt` | Python dependencies |

## Features

### Project Management

- Create projects.
- Join and leave projects.
- Search projects.
- Retrieve project details.
- Delete projects after checking hardware reservations.

### Budget Planning

- Retrieve unit price information.
- Retrieve department spending information.
- Compare requested items with a project budget.

### Notifications

Membership changes trigger notifications to the project creator through Novu.

Notifications run in the background. A notification failure does not prevent a successful membership update.

## Architecture

The frontend's Python backend calls the Projects service through gRPC.

The Projects service integrates with:

- **MongoDB Atlas**: Project information and membership.
- **Hardware service**: Outstanding checkout checks and reservation releases.
- **Users service**: User ID to username lookup.
- **Novu**: Membership notifications through REST.
- **Azure SQL**: Purchasing data used for price and budget queries.

Azure Data Factory refreshes public purchasing data from Austin, Dallas, and Texas every three days.

## Project Identity

A project is uniquely identified by:

```text
org_id + project_id
```

MongoDB enforces a unique compound index on `orgId` and `projectId`.

For Hardware service requests, the project identifier is combined into:

```text
AUS:testing
```

Project IDs and user IDs are case-sensitive.

## Prerequisites

- Python with virtual environment support
- Access to the required MongoDB Atlas and Azure SQL resources
- Hardware and Users service connection settings
- Docker, for container execution
- `grpcurl`, for command-line API testing

## Local Setup

Run the following commands from the repository root:

```bash
cd server-micro

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Configure Environment Variables

Configure the variables used by the connection and client modules.

Known integration settings include:

| Variable | Purpose |
|---|---|
| `HARDWARE_API_URL` | Hardware service address |
| `HARDWARE_API_USER` | Hardware authentication username |
| `HARDWARE_API_KEY` | Hardware authentication credential |
| `NOVU_SECRET_KEY` | Novu API key |
| `NOVU_API_URL` | Optional Novu API address |

Also configure the MongoDB, Azure SQL, and Users service variables expected by `database.py`, `azure_sql.py`, and `users_client.py`.

Use `.env.example` to document variable names and placeholder values. Keep actual credentials in a local `.env` file or deployment secrets.

A `.env` file is loaded only if the application explicitly supports it. Otherwise, export the variables in the shell before starting the server.

Do not commit actual credentials.

### Generate Protobuf Code

```bash
python generate_protos.py
```

The generator must compile:

```text
protos/projects.proto
protos/hardware.proto
protos/users.proto
```

Generated files include `*_pb2.py`, `*_pb2_grpc.py`, and, where enabled, `*_pb2.pyi`.

Regenerate these files whenever a protobuf contract changes.

### Start the gRPC Server

```bash
python grpc_server.py
```

The local examples below use:

```text
127.0.0.1:50051
```

Restart the server after changing Python code or regenerating protobuf modules.

## gRPC API

Service:

```text
projects.v1.ProjectsService
```

| RPC | Purpose |
|---|---|
| `CreateProject` | Create a project |
| `JoinProject` | Add a project member |
| `LeaveProject` | Remove a project member |
| `SearchProjects` | Search using optional filters |
| `GetProject` | Retrieve project details |
| `DeleteProject` | Release reservations and delete a project |
| `GetUnitPrice` | Retrieve unit price information |
| `GetDepartmentSpend` | Retrieve spending information |
| `GetBudgetContext` | Estimate costs against a budget |

Refer to `protos/projects.proto` for the complete request and response definitions.

## Project Rules

### Create Project

- Required text fields must pass server validation.
- The project description cannot be blank.
- The budget must be greater than zero.
- The hardware list must contain at least one item.
- Each hardware item requires a hardware ID and a nonnegative allocation.
- The creator is automatically added to `joined_users`.
- Duplicate organization and project ID combinations are rejected.

### Membership

Join and leave requests require the organization ID, project ID, and user ID.

Joining an existing membership is rejected. Leaving a project without being a member is also rejected.

Use the shared Users service ID for user references. The username lookup service expects a numeric ID represented as a string.

### Delete Project

Deletion follows this order:

1. Verify that the project exists.
2. Verify that the requesting user is the creator.
3. Check for outstanding hardware checkouts.
4. Reject deletion if any equipment is still checked out.
5. Retrieve and validate all project allocations.
6. Release positive reservations by setting their quantities to zero.
7. Delete the MongoDB project record after all release calls succeed.

Deletion does not automatically return physical equipment.

If a Hardware call fails, the project record is retained. Releases that already succeeded are not automatically rolled back.

## Error Handling

Errors use standard gRPC status codes with readable messages.

| Status | Meaning |
|---|---|
| `INVALID_ARGUMENT` | Missing or invalid input |
| `NOT_FOUND` | Requested project does not exist |
| `ALREADY_EXISTS` | Duplicate project or existing membership |
| `PERMISSION_DENIED` | Requesting user cannot delete the project |
| `FAILED_PRECONDITION` | Membership or hardware state prevents the operation |
| `UNAVAILABLE` | A required dependency is temporarily unavailable |
| `INTERNAL` | Unexpected server failure |

Hardware integration errors may preserve the downstream gRPC status.

## Manual Project API Testing

Start the local gRPC server before running these commands.

All examples use the same test project:

- Organization ID: `AUS`
- Project ID: `grpc-readme-test-001`
- Creator ID: `42`
- Additional member ID: `43`

Replace `42` and `43` with valid user IDs, and replace `YOUR_HARDWARE_ID` with a valid hardware ID.
Replace `HARDWARE_ID` with valid hardware ID.

Run the commands in order. If the test project already exists, use a new project ID consistently across all commands.

### 1. Create Project

Create a test project. The creator is automatically added to `joined_users`.

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001",
    "projectName": "gRPC Test Project",
    "projectDesc": "Temporary project for testing project operations",
    "creatorId": "42",
    "budget": "1000",
    "hardwareList": [
      {
        "hardwareId": "HARDWARE_ID",
        "allocation": 5
      }
    ]
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/CreateProject
```

Expected result: successful creation.

Repeating this request returns `ALREADY_EXISTS`.

### 2. Search Projects

Search for the test project using its organization and project ID.

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/SearchProjects
```

Expected result: the test project appears in `project_list`.

Depending on the configured filter combination logic, other matching projects may also appear.

### 3. Get Project

Retrieve the test project's full details.

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/GetProject
```

Expected result: `project_info` contains the project details, hardware requirements, and creator ID `42` in `joined_users`.

### 4. Join Project

Add user `43` to the test project.

Use a different user from the creator because the creator is already a member.

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001",
    "userId": "43"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/JoinProject
```

Expected result: successful membership update.

Repeating this request returns `ALREADY_EXISTS`.

Verify the updated membership:

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/GetProject
```

Expected result: `joined_users` contains both `42` and `43`.

### 5. Leave Project

Remove user `43` from the test project.

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001",
    "userId": "43"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/LeaveProject
```

Expected result: successful membership update.

Repeating this request returns `FAILED_PRECONDITION`.

Verify the updated membership:

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/GetProject
```

Expected result: `joined_users` contains `42` and no longer contains `43`.

### 6. Verify Delete Permission

Attempt to delete the project as user `43`, who is not the creator.

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001",
    "userId": "43"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/DeleteProject
```

Expected result: `PERMISSION_DENIED`. The project remains unchanged.

### 7. Delete Project

Delete the test project as its creator, user `42`.

This operation requires connectivity to the Hardware service. Any outstanding equipment must be returned through the normal hardware return workflow before deletion.

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001",
    "userId": "42"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/DeleteProject
```

Expected result: successful deletion after all required hardware reservation releases succeed.

If equipment is still checked out, the service returns `FAILED_PRECONDITION` and keeps the project.

### 8. Verify Deletion

Retrieve the same project again:

```bash
grpcurl -plaintext \
  -d '{
    "orgId": "AUS",
    "projectId": "grpc-readme-test-001"
  }' \
  127.0.0.1:50051 \
  projects.v1.ProjectsService/GetProject
```

Expected result: `NOT_FOUND`.

These commands are manual integration checks and do not replace API unit tests.

### Suggested Verification Scenarios

- Duplicate project creation returns `ALREADY_EXISTS`.
- Missing required input returns `INVALID_ARGUMENT`.
- Joining twice returns `ALREADY_EXISTS`.
- Leaving without membership returns `FAILED_PRECONDITION`.
- Retrieving a nonexistent project returns `NOT_FOUND`.
- A non-creator cannot delete a project.
- Outstanding hardware prevents project deletion.
- A dependency failure preserves the project record.

These manual checks do not replace API unit tests.

## Docker

From the repository root:

```bash
docker build -t projects-service ./server-micro
```

Run the container with the required environment variables:

```bash
docker run --rm \
  --env-file ./server-micro/.env \
  -p 50051:50051 \
  projects-service
```

For container access, the gRPC server must listen on:

```text
0.0.0.0:50051
```

The Docker build must generate the required protobuf modules before starting the application.

If Azure SQL access uses an ODBC driver, the image must also include the required system driver.

## Azure Deployment

The service is intended to run as a Docker container on Azure Container Apps.

Deployment requires:

1. Building and pushing the container image to a container registry.
2. Configuring the Container App to use that image.
3. Configuring gRPC-compatible HTTP/2 ingress and the correct target port.
4. Configuring environment variables and secret references.
5. Verifying database and downstream service connectivity.

Use the deployment scripts or cloud configuration included with the repository for the exact resource names and commands.

For a TLS-enabled public endpoint, use the deployed hostname and port `443`. Do not use the local `-plaintext` option.

## Files Excluded from Version Control

Exclude:

- `.env` files containing actual credentials
- `.venv/`
- `__pycache__/`
- `*.pyc`
- `.DS_Store`

Generated protobuf modules may be excluded if the build and local setup reliably regenerate them.

Always include the source `.proto` contracts and `generate_protos.py`.
