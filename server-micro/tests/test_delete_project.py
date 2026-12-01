"""Unit tests for the delete rules in services.delete_project.

The Hardware service and MongoDB are fakes, so these check the order of the
steps: creator check first, refuse while hardware is out, release reservations,
then delete, and keep the project if Hardware fails.
"""
from types import SimpleNamespace

import grpc
import pytest

import hardware_client
import services
from services import ProjectError

PROJECT = {"orgId": "DAL", "projectId": "demo", "creatorId": "user1"}


class FakeHardwareError(grpc.RpcError):
    def __init__(self, code):
        self._code = code

    def code(self):
        return self._code


@pytest.fixture
def world(monkeypatch):
    """Fake project store and Hardware service; records every call in order."""
    calls = []
    state = SimpleNamespace(checkouts=[], allocations=[], hardware_error=None,
                            calls=calls, deleted=False)

    monkeypatch.setattr(services, "get_project", lambda org, pid: dict(PROJECT))

    def checkouts(project_id, *, page=1, size=100):
        calls.append("list_checkouts")
        if state.hardware_error:
            raise FakeHardwareError(state.hardware_error)
        return state.checkouts

    def allocations(project_id, *, page=1, size=100):
        calls.append("list_allocations")
        return SimpleNamespace(items=state.allocations, total=len(state.allocations))

    def release(hardware_id, project_id, *, request_id):
        calls.append(f"release {hardware_id}")

    monkeypatch.setattr(hardware_client, "get_hardware_checkouts_list", checkouts)
    monkeypatch.setattr(hardware_client, "get_hardware_allocations_list", allocations)
    monkeypatch.setattr(hardware_client, "release_project_allocation", release)

    def delete_one(query):
        calls.append("delete")
        state.deleted = True
        return SimpleNamespace(deleted_count=1)

    monkeypatch.setattr(services.projects_collection, "delete_one", delete_one)
    return state


def allocation(hardware_id, quantity, out=0):
    return SimpleNamespace(project_id="DAL:demo", hardware_id=hardware_id,
                           quantity=quantity, out=out)


def test_only_creator_can_delete_and_hardware_is_not_called(world):
    with pytest.raises(ProjectError) as err:
        services.delete_project("DAL", "demo", "user2")
    assert err.value.code == "PERMISSION_DENIED"
    assert world.calls == []


def test_checked_out_hardware_blocks_delete(world):
    world.checkouts = [object()]
    with pytest.raises(ProjectError) as err:
        services.delete_project("DAL", "demo", "user1")
    assert err.value.code == "FAILED_PRECONDITION"
    assert not world.deleted


def test_allocation_with_units_out_blocks_delete(world):
    world.allocations = [allocation("HW1", 2, out=1)]
    with pytest.raises(ProjectError) as err:
        services.delete_project("DAL", "demo", "user1")
    assert err.value.code == "FAILED_PRECONDITION"
    assert not world.deleted


def test_releases_reservations_then_deletes(world):
    world.allocations = [allocation("HW2", 3), allocation("HW1", 2), allocation("HW3", 0)]
    services.delete_project("DAL", "demo", "user1")
    assert world.calls == ["list_checkouts", "list_allocations",
                           "release HW1", "release HW2", "delete"]


@pytest.mark.parametrize("code", [grpc.StatusCode.UNAVAILABLE,
                                  grpc.StatusCode.DEADLINE_EXCEEDED])
def test_hardware_failure_keeps_the_project(world, code):
    world.hardware_error = code
    with pytest.raises(ProjectError) as err:
        services.delete_project("DAL", "demo", "user1")
    assert err.value.code == code.name
    assert not world.deleted
