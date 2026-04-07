"""
IPython Kernel MCP Server

Exposes a persistent IPython kernel as MCP tools so Claude Code (or any
MCP-compatible agent) can execute Python interactively, inspect variables,
and export the session as a Jupyter notebook.
"""

from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent, ImageContent

from ipython_kernel_mcp.kernel import IPythonKernel

mcp = FastMCP(
    "ipython-kernel",
    instructions=(
        "You have access to a persistent IPython kernel. "
        "Use kernel_exec to run Python code — variables and imports persist across calls. "
        "Use kernel_inspect to peek at any variable. "
        "Use kernel_save_notebook to export the session as a .ipynb file."
    ),
)

_kernel: IPythonKernel | None = None


def get_kernel() -> IPythonKernel:
    global _kernel
    if _kernel is None:
        _kernel = IPythonKernel()
    return _kernel


@mcp.tool()
def kernel_exec(code: str) -> list[TextContent | ImageContent]:
    """
    Execute Python code in the persistent IPython kernel.
    Variables and imports survive between calls.
    Returns stdout, rich outputs (dataframes, text), and plots as images.
    """
    out, captured = get_kernel().exec(code)
    results: list[TextContent | ImageContent] = []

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
        if not hasattr(output, "data"):
            continue
        data = output.data
        # Images first — Claude can interpret them directly
        if "image/png" in data:
            results.append(
                ImageContent(type="image", data=data["image/png"], mimeType="image/png")
            )
        elif "image/jpeg" in data:
            results.append(
                ImageContent(type="image", data=data["image/jpeg"], mimeType="image/jpeg")
            )
        # HTML (e.g. pandas DataFrames) — send as text
        if "text/html" in data:
            results.append(TextContent(type="text", text=data["text/html"]))
        elif "text/plain" in data and "image/png" not in data:
            results.append(TextContent(type="text", text=data["text/plain"]))

    if not results:
        results.append(TextContent(type="text", text="[Executed successfully — no output]"))

    return results


@mcp.tool()
def kernel_inspect(var_name: str) -> str:
    """
    Return the repr() of a variable currently in the kernel namespace.
    Useful for checking the shape, type, or value of a variable.
    """
    return get_kernel().inspect(var_name)


@mcp.tool()
def kernel_list_vars() -> str:
    """
    List all user-defined variables in the kernel with their types.
    Helps orient yourself in the current kernel state.
    """
    vars_dict = get_kernel().list_vars()
    if not vars_dict:
        return "No user variables defined yet."
    lines = [f"{k}: {v}" for k, v in sorted(vars_dict.items())]
    return "\n".join(lines)


@mcp.tool()
def kernel_add_markdown(text: str) -> str:
    """
    Insert a markdown cell into the notebook at the current position.
    Use this to add section headings, observations, or commentary.
    """
    get_kernel().add_markdown(text)
    return "Markdown cell added."


@mcp.tool()
def kernel_restart() -> str:
    """
    Restart the IPython kernel — clears all variables, imports, and cell history.
    Use when you want a completely fresh state.
    """
    get_kernel().restart()
    return "Kernel restarted. All variables and history cleared."


@mcp.tool()
def kernel_save_notebook(
    path: str,
    save_html: bool = False,
    save_pdf: bool = False,
) -> str:
    """
    Export the current session as a Jupyter notebook (.ipynb).
    Optionally also export to HTML and/or PDF.
    All executed cells, outputs, and markdown notes are included.
    """
    saved = get_kernel().save_notebook(path, save_html=save_html, save_pdf=save_pdf)
    extras = []
    if save_html:
        extras.append(path.replace(".ipynb", ".html"))
    if save_pdf:
        extras.append(path.replace(".ipynb", ".pdf"))
    msg = f"Notebook saved: {saved}"
    if extras:
        msg += "\nAlso saved: " + ", ".join(extras)
    return msg


def main():
    mcp.run()


if __name__ == "__main__":
    main()
