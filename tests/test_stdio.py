"""The server as a client meets it: started as a program, spoken to over stdio.

No Blender is needed. ``BLENDER_PORT`` points at a port nothing listens on, so a
tool that reaches for Blender fails at once. The messages are written by hand so
the test does not depend on which mcp SDK is installed, which is the point: the
wire must look the same under 1.x and 2.x.
"""

import json
import os
import queue
import socket
import subprocess
import sys
import threading

import pytest

import blendmcp.server as server_module

REPLY_TIMEOUT = 60.0
PROTOCOL = "2025-06-18"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self):
        env = dict(os.environ)
        env.update(BLENDER_HOST="127.0.0.1", BLENDER_PORT=str(_free_port()))
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "blendmcp.server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self.lines = queue.Queue()
        self.stderr = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=lambda: self.stderr.extend(self.proc.stderr), daemon=True).start()
        self.next_id = 0

    def _read_stdout(self):
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, message):
        self.proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def ask(self, method, params=None):
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})
        while True:
            try:
                line = self.lines.get(timeout=REPLY_TIMEOUT)
            except queue.Empty:
                pytest.fail(f"no reply to {method} within {REPLY_TIMEOUT:.0f} s")
            if line is None:
                detail = b"".join(self.stderr).decode("utf-8", "replace")[-2000:]
                pytest.fail(f"the server closed its output before answering {method}:\n{detail}")
            # Every line on stdout must be a protocol message; anything else breaks a client.
            message = json.loads(line)
            if message.get("id") == self.next_id:
                assert "error" not in message, message
                return message["result"]

    def start(self):
        hello = self.ask(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "blendmcp-tests", "version": "0"},
            },
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return hello

    def stop(self):
        self.proc.stdin.close()
        try:
            return self.proc.wait(timeout=30)
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()


@pytest.fixture
def server():
    running = Server()
    try:
        yield running
    finally:
        # Always reap the child (also on Windows) and close our ends of its pipes.
        if running.proc.poll() is None:
            running.proc.kill()
        running.proc.wait()
        for pipe in (running.proc.stdin, running.proc.stdout, running.proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass


def _text(result):
    return "".join(part.get("text", "") for part in result["content"])


def test_a_session_over_stdio(server):
    hello = server.start()
    assert hello["serverInfo"]["name"] == "BlendMCP"

    tools = {tool["name"]: tool for tool in server.ask("tools/list")["tools"]}
    assert len(tools) == 29
    assert tools["get_object_info"]["inputSchema"]["required"] == ["object_name"]
    assert tools["get_object_info"]["description"].lstrip().startswith("Get detailed information")
    # The Context argument is the server's, never the model's.
    assert "ctx" not in tools["get_object_info"]["inputSchema"]["properties"]
    if server_module._READ:
        assert tools["execute_blender_code"]["annotations"]["destructiveHint"] is True
        assert tools["execute_blender_code"]["annotations"]["openWorldHint"] is True
        assert tools["delete_object"]["annotations"]["destructiveHint"] is True
        assert tools["get_scene_info"]["annotations"]["readOnlyHint"] is True
        assert all("annotations" in tool for tool in tools.values())

    prompts = server.ask("prompts/list")["prompts"]
    assert [prompt["name"] for prompt in prompts] == ["asset_creation_strategy"]

    # A tool that catches its error and returns the text.
    scene = server.ask("tools/call", {"name": "get_scene_info", "arguments": {}})
    assert scene["isError"] is False
    assert "Error getting scene info" in _text(scene)
    assert "Could not connect to Blender" in _text(scene)

    # A tool that raises (it returns an Image): the reason has to reach the caller.
    shot = server.ask("tools/call", {"name": "get_viewport_screenshot", "arguments": {}})
    assert shot["isError"] is True
    assert "Screenshot failed" in _text(shot)
    assert "Could not connect to Blender" in _text(shot)

    # Arguments that do not fit the tool: the caller is told which one.
    wrong = server.ask("tools/call", {"name": "get_object_info", "arguments": {"name": "Cube"}})
    assert wrong["isError"] is True
    assert "object_name" in _text(wrong)

    assert server.stop() == 0
