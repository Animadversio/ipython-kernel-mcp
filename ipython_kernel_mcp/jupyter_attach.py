"""
Attach mode: connects to an existing Jupyter kernel via jupyter_client.
Lets Claude operate inside a kernel that's already running in JupyterLab
or a standalone Jupyter server, preserving state across Claude Code sessions.
"""

import glob
import json
import os
import subprocess

import jupyter_core.paths
from jupyter_client import BlockingKernelClient
from jupyter_client.manager import KernelManager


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


def _real_home() -> str:
    """Return the real home directory from /etc/passwd, ignoring $HOME overrides."""
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except Exception:
        return os.path.expanduser("~")


def _conda_roots() -> list[str]:
    """Common conda/mamba root locations to search, in priority order."""
    home = _real_home()
    return [
        os.path.join(home, "miniforge3"),
        os.path.join(home, "mambaforge"),
        os.path.join(home, "miniconda3"),
        os.path.join(home, "anaconda3"),
        "/opt/homebrew/Caskroom/miniforge/base",
        "/opt/conda",
    ]


def find_conda_env_python(env_name: str) -> str:
    """
    Return the Python binary path for a named conda environment.
    Searches common conda root locations.
    Raises ValueError if not found.
    """
    roots = _conda_roots()
    for root in roots:
        if not os.path.isdir(root):
            continue
        if env_name == "base":
            python = os.path.join(root, "bin", "python")
        else:
            python = os.path.join(root, "envs", env_name, "bin", "python")
        if os.path.isfile(python):
            return python

    # Fallback: ask conda directly
    home = _real_home()
    for conda_bin in ["conda", os.path.join(home, "miniforge3", "bin", "conda")]:
        try:
            result = subprocess.run(
                [conda_bin, "env", "list", "--json"],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                envs = json.loads(result.stdout).get("envs", [])
                for env_path in envs:
                    if os.path.basename(env_path) == env_name or \
                       (env_name == "base" and env_path == envs[0]):
                        python = os.path.join(env_path, "bin", "python")
                        if os.path.isfile(python):
                            return python
        except Exception:
            pass

    raise ValueError(
        f"Conda env '{env_name}' not found. "
        f"Searched roots: {[r for r in roots if os.path.isdir(r)]}"
    )


def list_conda_envs() -> list[dict]:
    """
    List all available conda environments with their Python paths.
    """
    envs = []
    for root in _conda_roots():
        if not os.path.isdir(root):
            continue
        # base env
        base_python = os.path.join(root, "bin", "python")
        if os.path.isfile(base_python):
            envs.append({"name": "base", "python": base_python, "root": root})
        # named envs
        envs_dir = os.path.join(root, "envs")
        if os.path.isdir(envs_dir):
            for name in sorted(os.listdir(envs_dir)):
                python = os.path.join(envs_dir, name, "bin", "python")
                if os.path.isfile(python):
                    envs.append({"name": name, "python": python, "root": root})
        break  # use first found conda root
    return envs


def launch_kernel_in_env(env_name: str) -> tuple["JupyterAttachedKernel", KernelManager]:
    """
    Start a fresh Jupyter kernel using the Python from a named conda environment,
    then return a connected JupyterAttachedKernel and the KernelManager.

    The KernelManager must be kept alive (store it) or the kernel subprocess dies.
    Requires ipykernel to be installed in the target env.
    """
    python_path = find_conda_env_python(env_name)

    km = KernelManager()
    km.kernel_cmd = [python_path, "-m", "ipykernel_launcher", "-f", "{connection_file}"]
    km.start_kernel()

    client = km.client()
    client.start_channels()
    client.wait_for_ready(timeout=30)

    attached = JupyterAttachedKernel.__new__(JupyterAttachedKernel)
    attached.connection_file = km.connection_file
    attached.client = client
    attached.execution_count = 0
    return attached, km
