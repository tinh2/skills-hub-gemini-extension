"""
Integration tests for the skills-hub Gemini CLI extension.

Validates config schema correctness and MCP server reachability.
Run with: python3 -m pytest tests/integration_test.py -v
"""

import json
import os
import ssl
import urllib.request
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def load_toml(path: Path) -> dict:
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib
        except ImportError:
            # Fallback: minimal key=value parser sufficient for these files
            import re
            content = path.read_text()
            result = {}
            for match in re.finditer(r'^(\w+)\s*=\s*"""(.*?)"""', content, re.DOTALL | re.MULTILINE):
                result[match.group(1)] = match.group(2).strip()
            for match in re.finditer(r'^(\w+)\s*=\s*"([^"]*)"', content, re.MULTILINE):
                if match.group(1) not in result:
                    result[match.group(1)] = match.group(2)
            return result
    with open(path, "rb") as f:
        return tomllib.load(f)


class TestExtensionManifest:
    def setup_method(self):
        with open(ROOT / "gemini-extension.json") as f:
            self.manifest = json.load(f)

    def test_required_top_level_fields(self):
        for field in ("name", "version", "description", "mcpServers", "contextFileName"):
            assert field in self.manifest, f"Missing required field: {field}"

    def test_name_is_skills_hub(self):
        assert self.manifest["name"] == "skills-hub"

    def test_version_is_semver(self):
        import re
        assert re.match(r"^\d+\.\d+\.\d+$", self.manifest["version"]), (
            f"Version must be semver, got: {self.manifest['version']}"
        )

    def test_mcp_server_entry_exists(self):
        assert "skills-hub" in self.manifest["mcpServers"], (
            "mcpServers must contain a 'skills-hub' entry"
        )

    def _mcp_url(self):
        # Gemini CLI deprecated "httpUrl"; the manifest uses "url" with
        # "type": "http" (streamable HTTP). Accept either form.
        server = self.manifest["mcpServers"]["skills-hub"]
        if "url" in server:
            assert server.get("type") == "http", (
                "'url' without \"type\": \"http\" is treated as SSE by Gemini CLI"
            )
            return server["url"]
        return server["httpUrl"]

    def test_mcp_server_uses_https(self):
        url = self._mcp_url()
        assert url.startswith("https://"), f"MCP URL must use HTTPS, got: {url}"

    def test_mcp_server_points_to_correct_host(self):
        url = self._mcp_url()
        assert "skills-hub.ai" in url, f"MCP URL must point to skills-hub.ai, got: {url}"

    def test_context_file_name_matches_existing_file(self):
        context_file = self.manifest["contextFileName"]
        assert (ROOT / context_file).exists(), (
            f"contextFileName '{context_file}' does not exist in repo root"
        )


class TestCommandFiles:
    def test_install_command_has_description(self):
        data = load_toml(ROOT / "commands" / "install.toml")
        assert "description" in data and data["description"].strip()

    def test_install_command_has_prompt(self):
        data = load_toml(ROOT / "commands" / "install.toml")
        assert "prompt" in data and data["prompt"].strip()

    def test_install_command_prompt_contains_args_placeholder(self):
        data = load_toml(ROOT / "commands" / "install.toml")
        assert "{{args}}" in data["prompt"], (
            "install.toml prompt must contain {{args}} for slug substitution"
        )

    def test_install_command_references_install_skill_tool(self):
        data = load_toml(ROOT / "commands" / "install.toml")
        assert "install_skill" in data["prompt"], (
            "install.toml prompt must reference the install_skill MCP tool"
        )

    def test_search_command_has_description(self):
        data = load_toml(ROOT / "commands" / "search.toml")
        assert "description" in data and data["description"].strip()

    def test_search_command_has_prompt(self):
        data = load_toml(ROOT / "commands" / "search.toml")
        assert "prompt" in data and data["prompt"].strip()

    def test_search_command_prompt_contains_args_placeholder(self):
        data = load_toml(ROOT / "commands" / "search.toml")
        assert "{{args}}" in data["prompt"], (
            "search.toml prompt must contain {{args}} for query substitution"
        )

    def test_search_command_references_search_skills_tool(self):
        data = load_toml(ROOT / "commands" / "search.toml")
        assert "search_skills" in data["prompt"], (
            "search.toml prompt must reference the search_skills MCP tool"
        )

    def test_commands_directory_contains_only_expected_files(self):
        toml_files = sorted(p.name for p in (ROOT / "commands").glob("*.toml"))
        assert toml_files == ["install.toml", "search.toml"], (
            f"Unexpected files in commands/: {toml_files}"
        )


class TestContextFile:
    def test_gemini_md_exists(self):
        assert (ROOT / "GEMINI.md").exists()

    def test_gemini_md_references_mcp_tools(self):
        content = (ROOT / "GEMINI.md").read_text()
        for tool in ("search_skills", "get_skill_detail", "install_skill"):
            assert tool in content, f"GEMINI.md must document the {tool} MCP tool"

    def test_gemini_md_references_skills_hub_server(self):
        content = (ROOT / "GEMINI.md").read_text()
        assert "skills-hub" in content.lower()


class TestMCPServerReachability:
    """Smoke-checks that the MCP endpoint is live. Skipped if offline."""

    @pytest.mark.skipif(
        os.environ.get("SKIP_NETWORK_TESTS") == "1",
        reason="SKIP_NETWORK_TESTS=1",
    )
    def test_mcp_endpoint_is_reachable(self):
        url = "https://api.skills-hub.ai/mcp"
        ctx = ssl.create_default_context()
        req = urllib.request.Request(
            url, method="GET", headers={"User-Agent": "integration-test/1.0"}
        )
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=10) as r:
                assert r.status in (200, 204), f"Unexpected status: {r.status}"
        except urllib.error.HTTPError as e:
            # 4xx means server is up but rejected the bare GET — expected for MCP
            assert e.code < 500, (
                f"MCP server returned server error {e.code} — may be degraded"
            )
        except OSError as e:
            pytest.skip(f"Network unavailable: {e}")
