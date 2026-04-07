"""
IPython Kernel MCP Server

Two modes of operation:

  1. In-process (default): starts a fresh IPython InteractiveShell inside the
     MCP server process. State lives for the duration of the Claude Code session.

  2. Attach mode: connects to an already-running Jupyter kernel via
     jupyter_client. State persists across Claude Code sessions as long as the
     kernel stays alive (e.g. in a running JupyterLab server).

Use kernel_list_running / kernel_attach / kernel_detach to switch modes.
All other tools (kernel_exec, kernel_inspect, etc.) work in both modes.
"""

from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent, ImageContent

from ipython_kernel_mcp.kernel import IPythonKernel
from ipython_kernel_mcp.jupyter_attach import (
    JupyterAttachedKernel,
    list_running_kernels,
    list_conda_envs,
    launch_kernel_in_env,
)

mcp = FastMCP(
    "ipython-kernel",
    instructions=(
        "You have access to a persistent IPython kernel for interactive Python execution.\n\n"
        "DEFAULT ENV: This MCP server runs in the 'torch' conda environment (PyTorch, numpy, "
        "matplotlib, pandas, and ML libraries are available by default).\n\n"
        "SWITCHING ENVS: Call kernel_use_env('env_name') to switch to any conda environment "
        "on this machine. This starts a fresh kernel in that env and auto-attaches. "
        "Call kernel_list_envs() to see all available conda environments. "
        "Call kernel_detach() to return to the default torch env.\n\n"
        "ATTACH TO EXISTING KERNEL: If the user has a JupyterLab session running, "
        "call kernel_list_running() to see live kernels, then kernel_attach(kernel_id) "
        "to connect — state persists across Claude Code sessions.\n\n"
        "TOOLS SUMMARY:\n"
        "- kernel_exec(code): run Python, get stdout + images\n"
        "- kernel_inspect(var): repr() of any variable\n"
        "- kernel_list_vars(): show all variables\n"
        "- kernel_use_env(env_name): switch to a conda env\n"
        "- kernel_list_envs(): show available conda envs\n"
        "- kernel_save_notebook(path): export session as .ipynb\n"
        "- kernel_list_running(): see running Jupyter kernels\n"
        "- kernel_attach(id): attach to a running kernel\n"
        "- kernel_detach(): go back to default (torch) kernel\n"
        "- kernel_status(): show current mode and env\n"
    ),
)

# --- State -----------------------------------------------------------

_inprocess: IPythonKernel | None = None
_attached: JupyterAttachedKernel | None = None
_managed_km = None  # KernelManager for kernels we launched via kernel_use_env


def _get_inprocess() -> IPythonKernel:
    global _inprocess
    if _inprocess is None:
        _inprocess = IPythonKernel()
    return _inprocess


def _in_attach_mode() -> bool:
    return _attached is not None


# --- Shared tools (work in both modes) --------------------------------

@mcp.tool()
def kernel_exec(code: str) -> list[TextContent | ImageContent]:
    """
    Execute Python code in the active kernel (in-process or attached).
    Variables and imports persist between calls.
    Returns stdout, rich text outputs, and plots as images.
    """
    results: list[TextContent | ImageContent] = []

    if _in_attach_mode():
        stdout, stderr, rich_outputs, success, error_msg = _attached.exec(code)
        if not success:
            results.append(TextContent(type="text", text=f"[ERROR]\n{error_msg}"))
            if stderr:
                results.append(TextContent(type="text", text=stderr))
            return results
        if stdout:
            results.append(TextContent(type="text", text=stdout))
        if stderr:
            results.append(TextContent(type="text", text=f"[stderr]\n{stderr}"))
        for data in rich_outputs:
            _append_rich(results, data)
    else:
        out, captured = _get_inprocess().exec(code)
        if not out.success:
            parts = []
            if out.error_before_exec:
                parts.append(repr(out.error_before_exec))
            if out.error_in_exec:
                parts.append(f"{type(out.error_in_exec).__name__}: {out.error_in_exec}")
            results.append(TextContent(type="text", text="[ERROR]\n" + "\n".join(parts)))
            return results
        if captured.stdout:
            results.append(TextContent(type="text", text=captured.stdout))
        for output in captured.outputs:
            if hasattr(output, "data"):
                _append_rich(results, output.data)

    if not results:
        results.append(TextContent(type="text", text="[Executed successfully — no output]"))
    return results


def _append_rich(results: list, data: dict):
    if "image/png" in data:
        results.append(ImageContent(type="image", data=data["image/png"], mimeType="image/png"))
    elif "image/jpeg" in data:
        results.append(ImageContent(type="image", data=data["image/jpeg"], mimeType="image/jpeg"))
    if "text/html" in data:
        results.append(TextContent(type="text", text=data["text/html"]))
    elif "text/plain" in data and "image/png" not in data and "image/jpeg" not in data:
        results.append(TextContent(type="text", text=data["text/plain"]))


@mcp.tool()
def kernel_inspect(var_name: str) -> str:
    """Return repr() of a variable in the active kernel namespace."""
    if _in_attach_mode():
        return _attached.inspect(var_name)
    return _get_inprocess().inspect(var_name)


@mcp.tool()
def kernel_list_vars() -> str:
    """List user-defined variables and their types in the active kernel."""
    if _in_attach_mode():
        return _attached.list_vars()
    vars_dict = _get_inprocess().list_vars()
    if not vars_dict:
        return "No user variables defined yet."
    return "\n".join(f"{k}: {v}" for k, v in sorted(vars_dict.items()))


@mcp.tool()
def kernel_status() -> str:
    """Show which mode and env is active, plus execution count."""
    if _in_attach_mode():
        managed = _managed_km is not None
        mode = "managed (kernel_use_env)" if managed else "attached (external JupyterLab)"
        return (
            f"Mode: {mode}\n"
            f"Connection file: {_attached.connection_file}\n"
            f"Executions this session: {_attached.execution_count}"
        )
    k = _get_inprocess()
    import sys
    return (
        f"Mode: in-process (default torch env)\n"
        f"Python: {sys.executable}\n"
        f"Executions this session: {k.execution_count}\n"
        f"Notebook cells: {len(k.cells)}"
    )


# --- In-process only tools --------------------------------------------

@mcp.tool()
def kernel_add_markdown(text: str) -> str:
    """
    Insert a markdown cell into the notebook at the current position.
    Only available in in-process mode. Use for section headings or observations.
    """
    if _in_attach_mode():
        return "kernel_add_markdown is only available in in-process mode."
    _get_inprocess().add_markdown(text)
    return "Markdown cell added."


@mcp.tool()
def kernel_restart() -> str:
    """
    Restart the active kernel.
    In-process: clears all variables and history.
    Attached: sends a restart request to the remote kernel.
    """
    global _inprocess
    if _in_attach_mode():
        _attached.client.shutdown(restart=True)
        _attached.client.wait_for_ready(timeout=10)
        return "Attached kernel restarted."
    if _inprocess is not None:
        _inprocess.restart()
    return "In-process kernel restarted. All variables and history cleared."


@mcp.tool()
def kernel_save_notebook(
    path: str,
    save_html: bool = False,
    save_pdf: bool = False,
) -> str:
    """
    Export the in-process session as a Jupyter notebook (.ipynb).
    Optionally also export to HTML and/or PDF.
    Note: attach mode doesn't track cells — use JupyterLab to save there.
    """
    if _in_attach_mode():
        return (
            "kernel_save_notebook is only available in in-process mode.\n"
            "In attach mode, save the notebook from JupyterLab directly."
        )
    saved = _get_inprocess().save_notebook(path, save_html=save_html, save_pdf=save_pdf)
    extras = []
    if save_html:
        extras.append(path.replace(".ipynb", ".html"))
    if save_pdf:
        extras.append(path.replace(".ipynb", ".pdf"))
    msg = f"Notebook saved: {saved}"
    if extras:
        msg += "\nAlso saved: " + ", ".join(extras)
    return msg


# --- Attach mode tools ------------------------------------------------

@mcp.tool()
def kernel_list_running() -> str:
    """
    List all running Jupyter kernels on this machine (found in Jupyter runtime dir).
    Use kernel_attach with a kernel_id or connection_file path to connect to one.
    """
    kernels = list_running_kernels()
    if not kernels:
        return (
            "No running Jupyter kernels found.\n"
            "Start JupyterLab or a Jupyter notebook server first,\n"
            "then run a cell to activate the kernel."
        )
    lines = [f"Found {len(kernels)} running kernel(s):\n"]
    for k in kernels:
        lines.append(
            f"  kernel_id : {k['kernel_id']}\n"
            f"  kernel_name: {k['kernel_name']}\n"
            f"  connection : {k['connection_file']}\n"
        )
    return "\n".join(lines)


@mcp.tool()
def kernel_attach(kernel_id_or_connection_file: str) -> str:
    """
    Attach to a running Jupyter kernel.
    Pass either a kernel_id (from kernel_list_running) or a full path to a
    kernel connection file (kernel-<id>.json in the Jupyter runtime directory).
    Once attached, kernel_exec etc. operate on that kernel — state persists
    as long as the kernel is alive.
    """
    global _attached

    import jupyter_core.paths, os, glob

    cf = kernel_id_or_connection_file
    # If it's just an ID, resolve to connection file
    if not os.path.isfile(cf):
        runtime_dir = jupyter_core.paths.jupyter_runtime_dir()
        candidate = os.path.join(runtime_dir, f"kernel-{cf}.json")
        if os.path.isfile(candidate):
            cf = candidate
        else:
            # fuzzy match
            matches = glob.glob(os.path.join(runtime_dir, f"*{cf}*.json"))
            if len(matches) == 1:
                cf = matches[0]
            elif len(matches) > 1:
                return f"Ambiguous kernel id — matches: {matches}\nBe more specific."
            else:
                return f"Could not find connection file for: {kernel_id_or_connection_file}"

    if _attached is not None:
        _attached.close()

    try:
        _attached = JupyterAttachedKernel(cf)
    except Exception as e:
        _attached = None
        return f"Failed to attach: {e}"

    return f"Attached to kernel.\nConnection file: {cf}\nUse kernel_exec to run code."


@mcp.tool()
def kernel_list_envs() -> str:
    """
    List all conda/mamba environments available on this machine with their Python paths.
    Use kernel_use_env(env_name) to switch to any of them.
    The default env is 'torch'.
    """
    envs = list_conda_envs()
    if not envs:
        return "No conda environments found."
    lines = [f"{'Name':<20} Python"]
    lines.append("-" * 50)
    for e in envs:
        lines.append(f"{e['name']:<20} {e['python']}")
    return "\n".join(lines)


@mcp.tool()
def kernel_use_env(env_name: str) -> str:
    """
    Start a fresh kernel in a named conda environment and attach to it.
    Requires ipykernel to be installed in that environment.
    Use kernel_list_envs() to see available environments.
    Examples: kernel_use_env('torch'), kernel_use_env('base'), kernel_use_env('oi')
    Call kernel_detach() to return to the default torch kernel.
    """
    global _attached, _managed_km

    # Stop previously managed kernel if any
    if _managed_km is not None:
        try:
            _managed_km.shutdown_kernel(now=True)
        except Exception:
            pass
        _managed_km = None

    if _attached is not None:
        try:
            _attached.close()
        except Exception:
            pass
        _attached = None

    try:
        _attached, _managed_km = launch_kernel_in_env(env_name)
    except Exception as e:
        return f"Failed to start kernel in env '{env_name}': {e}"

    # Quick sanity check
    stdout, _, _, success, err = _attached.exec(
        "import sys; print(sys.executable); print(sys.version.split()[0])"
    )
    python_info = stdout.strip() if success else f"(check failed: {err})"
    return (
        f"Kernel started in conda env '{env_name}'.\n"
        f"Python: {python_info}\n"
        f"Call kernel_detach() to return to the default torch kernel."
    )


@mcp.tool()
def kernel_detach() -> str:
    """
    Detach from the current attached/managed kernel and return to the default
    in-process torch kernel.
    If the kernel was launched via kernel_use_env, it will be shut down.
    If attached to an external JupyterLab kernel, only the connection is closed.
    """
    global _attached, _managed_km
    if not _in_attach_mode():
        return "Not currently attached to any kernel. Already in default (torch) in-process mode."
    _attached.close()
    _attached = None
    if _managed_km is not None:
        try:
            _managed_km.shutdown_kernel(now=True)
        except Exception:
            pass
        _managed_km = None
        return "Managed kernel shut down. Back to default in-process torch kernel."
    return "Detached. Back to default in-process torch kernel."


# --- Entry point ------------------------------------------------------

def main():
    mcp.run()


if __name__ == "__main__":
    main()
