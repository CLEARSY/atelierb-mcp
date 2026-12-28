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

"""Tests for bbatch wrapper."""

import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest

from atelierb_mcp.bbatch_wrapper import BbatchResult, BbatchWrapper


class TestBbatchResult:
    """Tests for BbatchResult dataclass."""

    def test_success_result(self):
        """Test successful result."""
        result = BbatchResult(
            success=True,
            output="Operation completed",
            command="spl",
        )
        assert result.success is True
        assert result.error is None

    def test_error_result(self):
        """Test error result."""
        result = BbatchResult(
            success=False,
            output="",
            error="Command failed",
            command="invalid",
        )
        assert result.success is False
        assert result.error == "Command failed"


class TestBbatchWrapperIntegration:
    """Integration tests for BbatchWrapper (requires actual bbatch)."""

    @pytest.mark.integration
    async def test_list_projects(self):
        """Test listing projects with real bbatch."""
        wrapper = BbatchWrapper()
        result = await wrapper.list_projects()

        # This test requires actual bbatch installation
        assert result.output is not None
        assert "interpretation" in result.output.lower()

    @pytest.mark.integration
    async def test_get_version(self):
        """Test getting version with real bbatch."""
        wrapper = BbatchWrapper()
        result = await wrapper.get_version()

        assert result.output is not None


@pytest.mark.parametrize(
    "path",
    sorted(
        p
        for p in (Path(__file__).parent / "fixtures").iterdir()
        if p.suffix in {".txt", ".po", ".pmi"}
    ),
    ids=lambda path: path.name,
)
async def test_fixture_diagnostics(path):
    # Replay the bytes unmodified, including CRLF. PO and PMI files are
    # negative controls, not examples of command output.
    result = await BbatchWrapper(Path(sys.executable)).execute(
        f"import sys; sys.stdout.buffer.write({path.read_bytes()!r})"
    )
    assert result.output == path.read_bytes().decode()
    assert result.success is (path.name != "project_mechanisms_not_ng.txt")


@pytest.mark.parametrize(
    ("text", "success"),
    [
        ("ErrorHandler", True),
        ("Operation_error_reset", True),
        ("0 error(s)", True),
        ("0 errors", True),
        ("10 errors", False),
        ("1 error(s)", False),
        ("0 errors\nError: component not found", False),
        ("BBATCH (ERROR): unknown project 'foo'", False),
        ("Unknown function name: 0", False),
        ("Interpretation aborted at line 2", False),
    ],
)
async def test_diagnostic_fragments(text, success):
    # Exercise individual tokens and count mutations, not simulated transcripts.
    result = await BbatchWrapper(Path(sys.executable)).execute(f"print({text!r})")
    assert result.success is success


@pytest.mark.parametrize(
    "code", ["raise SystemExit(1)", "import sys; print('Error:', file=sys.stderr)"]
)
async def test_execution_failure(code):
    result = await BbatchWrapper(Path(sys.executable)).execute(code)
    assert not result.success


async def test_timeout_reaps_child():
    wrapper = BbatchWrapper(Path(sys.executable), timeout=0.2)
    child = await asyncio.create_subprocess_exec(
        sys.executable, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
    )
    try:
        with patch("asyncio.create_subprocess_exec", return_value=child):
            result = await wrapper.execute("import time; time.sleep(30)")
        assert not result.success and result.error and "timed out" in result.error
        assert child.returncode is not None
        if os.name == "posix":
            with pytest.raises(ProcessLookupError):
                os.kill(child.pid, 0)
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


def test_explicit_zero_timeout():
    assert BbatchWrapper(timeout=0).timeout == 0


async def test_timeout_does_not_wait_forever_for_inherited_pipes():
    # asyncio may have reaped the child but still be waiting for EOF.
    child = Mock(returncode=-9)
    child.communicate = AsyncMock(side_effect=TimeoutError)
    child.wait = AsyncMock(side_effect=asyncio.Event().wait)
    with patch("asyncio.create_subprocess_exec", return_value=child):
        result = await asyncio.wait_for(BbatchWrapper().execute("v"), timeout=2)
    assert not result.success and result.error and "timed out" in result.error
    child.kill.assert_called_once_with()
    child.wait.assert_awaited_once_with()


async def test_prefixed_diagnostics_and_resource_keys():
    wrapper = BbatchWrapper(Path(sys.executable))
    for text, expected in [
        ("src/Airlock.mch:12:5: error: unknown identifier", False),
        ("*** ERROR: component not found", False),
        ("ATB*B2RUST*Error : ErrorHandler", True),
        ("Operation_error_reset: 0 error(s)", True),
    ]:
        result = await wrapper.execute(f"print({text!r})")
        assert result.success is expected, text
