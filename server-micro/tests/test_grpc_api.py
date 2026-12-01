"""Unit tests for every gRPC call in projects.proto.

Each test replaces the database and outside services with fakes, then checks the
response or the gRPC status code the caller would get.
"""
import pytest
from pymongo.errors import ConnectionFailure

import grpc_server
import projects_pb2 as pb
import services
from services import ProjectError


@pytest.fixture
def api(monkeypatch):
    sent = []
    monkeypatch.setattr(grpc_server, "notify_creator",
                        lambda *args: sent.append(args))
    service = grpc_server.ProjectsService()
    service.sent = sent
    return service


def create_request(**overrides):
    fields = dict(org_id="DAL", project_id="demo", project_name="Tablets",
                  project_desc="For field reports", creator_id="user1", budget=3000)
    fields.update(overrides)
    return pb.CreateProjectRequest(**fields)


# ------------------------------------------------------------ CreateProject

def test_create_project_saves_project(api, context, monkeypatch):
    saved = {}
    monkeypatch.setattr(services, "create_project", lambda p: saved.update(p))
    response = api.CreateProject(create_request(), context)
    assert response.success is True
    assert saved["projectId"] == "demo" and saved["creatorId"] == "user1"
    assert saved["hardwareList"] == []


@pytest.mark.parametrize("field", ["org_id", "project_id", "project_name",
                                   "project_desc", "creator_id"])
def test_create_project_requires_each_field(api, context, status, StatusCode, field):
    request = create_request(**{field: "  "})
    assert status(api.CreateProject, request, context) == StatusCode.INVALID_ARGUMENT


def test_create_project_rejects_negative_budget(api, context, status, StatusCode, monkeypatch):
    monkeypatch.setattr(services, "create_project", lambda p: None)
    request = create_request(budget=-1)
    assert status(api.CreateProject, request, context) == StatusCode.INVALID_ARGUMENT


def test_create_project_duplicate_is_already_exists(api, context, status, StatusCode, monkeypatch):
    def duplicate(project):
        raise ProjectError("ALREADY_EXISTS", "Project already exists")
    monkeypatch.setattr(services, "create_project", duplicate)
    assert status(api.CreateProject, create_request(), context) == StatusCode.ALREADY_EXISTS


def test_database_down_is_unavailable(api, context, status, StatusCode, monkeypatch):
    def down(project):
        raise ConnectionFailure("no route")
    monkeypatch.setattr(services, "create_project", down)
    assert status(api.CreateProject, create_request(), context) == StatusCode.UNAVAILABLE


# ------------------------------------------------------------ Join / Leave

def test_join_project_succeeds_and_notifies_creator(api, context, monkeypatch):
    monkeypatch.setattr(services, "join_project", lambda *args: None)
    request = pb.MembershipRequest(org_id="DAL", project_id="demo",
                                   user_id="user2", user_name="Maria")
    assert api.JoinProject(request, context).success is True
    assert api.sent == [("member-joined", "DAL", "demo", "user2", "Maria")]


def test_join_missing_project_is_not_found(api, context, status, StatusCode, monkeypatch):
    def missing(*args):
        raise ProjectError("NOT_FOUND", "Project not found")
    monkeypatch.setattr(services, "join_project", missing)
    request = pb.MembershipRequest(org_id="DAL", project_id="nope", user_id="user2")
    assert status(api.JoinProject, request, context) == StatusCode.NOT_FOUND
    assert api.sent == []


def test_leave_when_not_member_is_failed_precondition(api, context, status, StatusCode, monkeypatch):
    def not_member(*args):
        raise ProjectError("FAILED_PRECONDITION", "User is not a member")
    monkeypatch.setattr(services, "leave_project", not_member)
    request = pb.MembershipRequest(org_id="DAL", project_id="demo", user_id="user9")
    assert status(api.LeaveProject, request, context) == StatusCode.FAILED_PRECONDITION


def test_leave_without_name_sends_empty_name(api, context, monkeypatch):
    monkeypatch.setattr(services, "leave_project", lambda *args: None)
    request = pb.MembershipRequest(org_id="DAL", project_id="demo", user_id="user2")
    assert api.LeaveProject(request, context).success is True
    assert api.sent == [("member-left", "DAL", "demo", "user2", "")]


# ------------------------------------------------------------ Search / Get

def test_search_returns_project_summaries(api, context, monkeypatch):
    monkeypatch.setattr(services, "search_projects", lambda *args: [
        {"projectId": "demo", "projectName": "Tablets", "orgId": "DAL",
         "joined_users": ["user1", "user2"]}])
    response = api.SearchProjects(pb.SearchProjectsRequest(user_id="user2"), context)
    assert [p.project_id for p in response.project_list] == ["demo"]
    assert list(response.project_list[0].joined_users) == ["user1", "user2"]


def test_search_with_no_match_is_empty_list(api, context, monkeypatch):
    monkeypatch.setattr(services, "search_projects", lambda *args: [])
    response = api.SearchProjects(pb.SearchProjectsRequest(), context)
    assert len(response.project_list) == 0


def test_get_project_returns_details(api, context, monkeypatch):
    monkeypatch.setattr(services, "get_project", lambda org, pid: {
        "orgId": org, "projectId": pid, "projectName": "Tablets",
        "creatorId": "user1", "budget": 3000,
        "hardwareList": [{"hardwareId": "HW1", "allocation": 2}],
        "joined_users": ["user1"]})
    info = api.GetProject(pb.GetProjectRequest(org_id="DAL", project_id="demo"),
                          context).project_info
    assert info.creator_id == "user1" and info.budget == 3000
    assert info.hardware_list[0].hardware_id == "HW1"


def test_get_missing_project_is_not_found(api, context, status, StatusCode, monkeypatch):
    def missing(*args):
        raise ProjectError("NOT_FOUND", "Project not found")
    monkeypatch.setattr(services, "get_project", missing)
    request = pb.GetProjectRequest(org_id="DAL", project_id="nope")
    assert status(api.GetProject, request, context) == StatusCode.NOT_FOUND


# ------------------------------------------------------------ DeleteProject

def test_delete_project_succeeds(api, context, monkeypatch):
    calls = []
    monkeypatch.setattr(services, "delete_project", lambda *args: calls.append(args))
    request = pb.DeleteProjectRequest(org_id="DAL", project_id="demo", user_id="user1")
    assert api.DeleteProject(request, context).success is True
    assert calls == [("DAL", "demo", "user1")]


@pytest.mark.parametrize("code", ["PERMISSION_DENIED", "FAILED_PRECONDITION",
                                  "UNAVAILABLE", "DEADLINE_EXCEEDED"])
def test_delete_errors_keep_their_status_code(api, context, status, StatusCode, monkeypatch, code):
    def refuse(*args):
        raise ProjectError(code, "refused")
    monkeypatch.setattr(services, "delete_project", refuse)
    request = pb.DeleteProjectRequest(org_id="DAL", project_id="demo", user_id="user2")
    assert status(api.DeleteProject, request, context) == StatusCode[code]


# ------------------------------------------------------------ Price context

AUSTIN = {"median": 900.0, "low": 750.0, "high": 1100.0, "purchases": 40}


def test_unit_price_returns_austin_stats_and_freshness(api, context, monkeypatch):
    monkeypatch.setattr(grpc_server, "austin_unit_price", lambda c: AUSTIN)
    monkeypatch.setattr(grpc_server, "source_as_of", lambda s: "2026-11-29T08:11:32")
    response = api.GetUnitPrice(pb.GetUnitPriceRequest(category="Laptops"), context)
    assert response.austin.available and response.austin.stats.median == 900.0
    assert not response.dallas.available and not response.texas.available
    assert response.data_as_of == "2026-11-29T08:11:32"


def test_unit_price_requires_category(api, context, status, StatusCode):
    request = pb.GetUnitPriceRequest(category=" ")
    assert status(api.GetUnitPrice, request, context) == StatusCode.INVALID_ARGUMENT


def test_unit_price_sql_down_is_unavailable(api, context, status, StatusCode, monkeypatch):
    def down(category):
        raise RuntimeError("40613 database not currently available")
    monkeypatch.setattr(grpc_server, "austin_unit_price", down)
    request = pb.GetUnitPriceRequest(category="Laptops")
    assert status(api.GetUnitPrice, request, context) == StatusCode.UNAVAILABLE


def test_department_spend_returns_each_source(api, context, monkeypatch):
    dallas = {"typicalYearly": 5000.0, "low": 1000.0, "high": 9000.0,
              "departments": 12, "years": [2025, 2026]}
    monkeypatch.setattr(grpc_server, "department_spend", lambda k: {
        "Austin": "not available", "Dallas": dallas, "Texas": "not available"})
    response = api.GetDepartmentSpend(pb.GetDepartmentSpendRequest(keyword="computer"),
                                      context)
    assert response.dallas.available and response.dallas.stats.departments == 12
    assert not response.austin.available


def test_department_spend_needs_three_characters(api, context, status, StatusCode):
    request = pb.GetDepartmentSpendRequest(keyword="pc")
    assert status(api.GetDepartmentSpend, request, context) == StatusCode.INVALID_ARGUMENT


def test_budget_context_totals_and_compares_budget(api, context, monkeypatch):
    monkeypatch.setattr(grpc_server, "austin_unit_price", lambda c: AUSTIN)
    request = pb.GetBudgetContextRequest(
        org_id="DAL", budget=3000,
        items=[pb.BudgetItem(description="Laptops", quantity=3)])
    response = api.GetBudgetContext(request, context)
    assert response.total_estimate.typical == 2700.0
    assert response.unpriced_items == 0
    assert response.within_budget is True


def test_budget_context_unpriced_item_leaves_verdict_unset(api, context, monkeypatch):
    monkeypatch.setattr(grpc_server, "austin_unit_price", lambda c: "not available")
    request = pb.GetBudgetContextRequest(
        org_id="DAL", budget=3000,
        items=[pb.BudgetItem(description="Mystery item", quantity=1)])
    response = api.GetBudgetContext(request, context)
    assert response.unpriced_items == 1
    assert not response.HasField("within_budget")


@pytest.mark.parametrize("items", [[], [pb.BudgetItem(description="Laptops", quantity=0)]])
def test_budget_context_validates_items(api, context, status, StatusCode, items):
    request = pb.GetBudgetContextRequest(org_id="DAL", budget=3000, items=items)
    assert status(api.GetBudgetContext, request, context) == StatusCode.INVALID_ARGUMENT
