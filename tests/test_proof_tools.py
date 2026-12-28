# Copyright (C) 2026 CLEARSY (https://www.clearsy.com)
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of atelierb-mcp.
#
# atelierb-mcp is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# atelierb-mcp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with atelierb-mcp. If not, see <https://www.gnu.org/licenses/>.

"""Regression tests for proof tool execution and validation."""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from atelierb_mcp.bbatch_wrapper import BbatchResult
from atelierb_mcp.tools import proof_tools

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def batch(monkeypatch):
    batch = AsyncMock()
    batch.make_all.return_value = BbatchResult(True, "")
    batch.prove.return_value = BbatchResult(True, "")
    monkeypatch.setattr(proof_tools, "bbatch", batch)
    return batch


@pytest.mark.parametrize(
    "reply",
    [
        BbatchResult(False, "", "bbatch executable not found"),
        BbatchResult(False, "", "Command timed out"),
        BbatchResult(False, "Interpretation aborted at line 2"),
        BbatchResult(False, ""),
        BbatchResult(True, ""),
    ],
)
async def test_failed_execution_never_passes_project_check(batch, reply):
    batch.project_check.return_value = reply
    result = await proof_tools.atelierb_project_check("P", "M")
    assert result["success"] is False and result["check_passed"] is False
    assert result["error"] and result["raw_output"] == reply.output


async def test_failed_check_is_a_verdict(batch):
    batch.project_check.return_value = BbatchResult(True, "Project Checking failed")
    result = await proof_tools.atelierb_project_check("P", "M")
    assert result["success"] is True and result["check_passed"] is False


@pytest.mark.parametrize("action", ["0", "t\npr", "pr ", ""])
async def test_invalid_action_never_runs(batch, action):
    result = await proof_tools.atelierb_make_all("P", action)
    assert result["success"] is False and result["valid_actions"] == ["t", "po", "pr"]
    batch.make_all.assert_not_awaited()


@pytest.mark.parametrize("force", [True, "0"])
async def test_invalid_make_all_force(batch, force):
    result = await proof_tools.atelierb_make_all("P", "pr", force)
    assert result["success"] is False
    batch.make_all.assert_not_awaited()


@pytest.mark.parametrize("action", ["t", "po", "pr"])
async def test_make_all_actions(batch, action):
    result = await proof_tools.atelierb_make_all("P", action)
    assert result["success"] and result["action"] == action
    batch.make_all.assert_awaited_once_with("P", action, None)


@pytest.mark.parametrize(
    "kwargs",
    [{"timeout_seconds": v} for v in (True, False, -1, 0.5, "0")]
    + [{"force": v} for v in (True, 1.0, 4)],
)
async def test_invalid_proof_arguments_never_run(batch, kwargs):
    result = await proof_tools.atelierb_prove("P", "M", **kwargs)
    assert result["success"] is False
    batch.prove.assert_not_awaited()


@pytest.mark.parametrize("force", [-7, -3, -2, 0, 3, 10, 13])
async def test_proof_force_and_zero_timeout(batch, force):
    result = await proof_tools.atelierb_prove("P", "M", force, timeout_seconds=0)
    assert result["success"]
    batch.prove.assert_awaited_once_with("P", "M", force, 0)


async def test_zero_proof_timeout(batch):
    output = (FIXTURES / "timeout.txt").read_text()
    batch.proof_timeout.return_value = BbatchResult(True, output)
    result = await proof_tools.atelierb_proof_timeout()
    assert result["success"] and result["timeout_seconds"] == 0 and result["no_timeout"]


async def test_missing_proof_timeout(batch):
    batch.proof_timeout.return_value = BbatchResult(True, "")
    result = await proof_tools.atelierb_proof_timeout()
    assert result["success"] is False and result["error"] and result["raw_output"] == ""


async def test_not_ng_hint_survives_abort(batch):
    output = (FIXTURES / "project_mechanisms_not_ng.txt").read_text()
    batch.project_proof_mechanisms.return_value = BbatchResult(False, output)
    result = await proof_tools.atelierb_list_proof_mechanisms("P")
    assert result["success"] is False and result["hint"]


@pytest.mark.parametrize("name", ["typecheck", "b0check", "generate_rust"])
async def test_error_in_component_name(batch, name):
    command = "translate_to_rust" if name == "generate_rust" else name
    getattr(batch, command).return_value = BbatchResult(True, "ErrorHandler_i")
    result = await getattr(proof_tools, f"atelierb_{name}")("P", "ErrorHandler_i")
    assert result["success"] is True


@pytest.mark.parametrize("success", [True, False])
async def test_rust_installation_path_hint(batch, success):
    output = r"b2rust execution started on component Files\Atelier"
    batch.translate_to_rust.return_value = BbatchResult(success, output)
    result = await proof_tools.atelierb_generate_rust("P", "M_i")
    assert result["success"] is False and result["hint"]


async def test_project_check_verdict_with_diagnostics(batch):
    output = "Error: component not found\nProject Checking failed"
    batch.project_check.return_value = BbatchResult(False, output)
    result = await proof_tools.atelierb_project_check("P", "M")
    assert result["success"] is True and result["check_passed"] is False
    assert result["raw_output"] == output and "error" not in result


async def test_rust_reported_component_name(batch):
    marker = "b2rust execution started on component "
    batch.translate_to_rust.return_value = BbatchResult(True, marker + r"Tools\AtelierB")
    result = await proof_tools.atelierb_generate_rust("P", "M_i")
    assert result["success"] is False and result["hint"]

    component = "ErrorHandler_" + "long_name_" * 4 + "i"
    batch.translate_to_rust.return_value = BbatchResult(True, marker + component)
    result = await proof_tools.atelierb_generate_rust("P", component)
    assert result["success"] is True and "hint" not in result
