"""
Attach mode: connects to an existing Jupyter kernel via jupyter_client.
Lets Claude operate inside a kernel that's already running in JupyterLab
or a standalone Jupyter server, preserving state across Claude Code sessions.
"""

import glob
import json
import os

import jupyter_core.paths
from jupyter_client import BlockingKernelClient


class JupyterAttachedKernel:
    """Wraps a BlockingKernelClient connected to a running Jupyter kernel."""

    def __init__(self, connection_file: str):
        self.connection_file = connection_file
        self.client = BlockingKernelClient(connection_file=connection_file)
        self.client.load_connection_file()
        self.client.start_channels()
        self.client.wait_for_ready(timeout=10)
        self.execution_count = 0

    def exec(self, code: str) -> tuple[str, str, list[dict], bool, str | None]:
        """
        Execute code. Returns (stdout, stderr, rich_outputs, success, error_msg).
        rich_outputs is a list of MIME data dicts (same format as display_data).
        """
        self.client.execute(code)
        stdout = ""
        stderr = ""
        rich_outputs: list[dict] = []
        success = True
        error_msg: str | None = None

        while True:
            try:
                msg = self.client.get_iopub_msg(timeout=30)
            except Exception:
                break

            msg_type = msg["msg_type"]
            content = msg["content"]

            if msg_type == "stream":
                if content["name"] == "stdout":
                    stdout += content["text"]
                else:
                    stderr += content["text"]
            elif msg_type in ("display_data", "execute_result"):
                rich_outputs.append(content.get("data", {}))
            elif msg_type == "error":
                success = False
                error_msg = f"{content['ename']}: {content['evalue']}"
            elif msg_type == "status" and content.get("execution_state") == "idle":
                break

        self.execution_count += 1
        return stdout, stderr, rich_outputs, success, error_msg

    def inspect(self, var_name: str) -> str:
        stdout, _, _, success, error = self.exec(f"print(repr({var_name}))")
        if not success:
            return f"Error: {error}"
        return stdout.strip()

    def list_vars(self) -> str:
        stdout, _, _, _, _ = self.exec(
            "import sys\n"
            "_vars = {k: type(v).__name__ for k, v in locals().items() if not k.startswith('_')}\n"
            "print(_vars)"
        )
        # Simpler: use %whos magic
        stdout2, _, _, _, _ = self.exec("%whos")
        return stdout2 or stdout

    def close(self):
        self.client.stop_channels()


def list_running_kernels() -> list[dict]:
    """
    Find all running Jupyter kernels by scanning the Jupyter runtime directory
    for connection files.
    """
    runtime_dir = jupyter_core.paths.jupyter_runtime_dir()
    connection_files = glob.glob(os.path.join(runtime_dir, "kernel-*.json"))
    kernels = []
    for cf in sorted(connection_files):
        try:
            with open(cf) as f:
                info = json.load(f)
            kernel_id = os.path.basename(cf).replace("kernel-", "").replace(".json", "")
            kernels.append(
                {
                    "kernel_id": kernel_id,
                    "connection_file": cf,
                    "ip": info.get("ip", "127.0.0.1"),
                    "transport": info.get("transport", "tcp"),
                    "shell_port": info.get("shell_port"),
                    "kernel_name": info.get("kernel_name", "unknown"),
                }
            )
        except Exception:
            pass
    return kernels
