"""
IPython kernel wrapper — manages a persistent in-process IPython shell
and tracks executed cells for notebook export.
"""

import IPython
import IPython.utils.io
from IPython.core.interactiveshell import InteractiveShell
import nbformat
from nbformat.v4 import new_notebook, new_code_cell, new_output, new_markdown_cell


class IPythonKernel:
    """Wraps a persistent IPython InteractiveShell with notebook tracking."""

    def __init__(self):
        self.shell = InteractiveShell.instance()
        self.cells = []
        self.execution_count = 0

    def exec(self, code: str):
        """
        Execute code in the kernel. Returns (out, captured).
        - out.success: bool
        - out.error_in_exec: exception or None
        - captured.stdout / .stderr / .outputs: text and rich outputs
        """
        self.execution_count += 1
        with IPython.utils.io.capture_output() as captured:
            out = self.shell.run_cell(code)
        self.cells.append(self._build_cell(code, out, captured))
        return out, captured

    def inspect(self, var_name: str) -> str:
        """Return repr of a variable from the kernel namespace."""
        try:
            val = self.shell.user_ns[var_name]
            return repr(val)
        except KeyError:
            return f"NameError: '{var_name}' not found in kernel namespace"

    def list_vars(self) -> dict:
        """Return {name: type_name} for all user-defined variables."""
        skip = {"In", "Out", "exit", "quit", "get_ipython", "open"}
        return {
            k: type(v).__name__
            for k, v in self.shell.user_ns.items()
            if not k.startswith("_") and k not in skip
        }

    def restart(self):
        """Clear all variables and reset notebook cell history."""
        self.shell.reset()
        self.cells.clear()
        self.execution_count = 0

    def add_markdown(self, text: str):
        """Add a markdown cell to the notebook (e.g. for section headings)."""
        self.cells.append(new_markdown_cell(source=text))

    def save_notebook(self, path: str, save_html: bool = False, save_pdf: bool = False) -> str:
        """Export the session as a Jupyter notebook, optionally also as HTML/PDF."""
        nb = new_notebook()
        nb.cells = list(self.cells)
        with open(path, "w", encoding="utf-8") as f:
            nbformat.write(nb, f)
        if save_html:
            from nbconvert import HTMLExporter
            body, _ = HTMLExporter().from_notebook_node(nb)
            html_path = path.replace(".ipynb", ".html")
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(body)
        if save_pdf:
            from nbconvert import PDFExporter
            body, _ = PDFExporter().from_notebook_node(nb)
            pdf_path = path.replace(".ipynb", ".pdf")
            with open(pdf_path, "wb") as f:
                f.write(body)
        return path

    def _build_cell(self, code: str, out, captured) -> nbformat.NotebookNode:
        cell = new_code_cell(source=code)
        cell.execution_count = self.execution_count

        if not out.success:
            for err in (out.error_before_exec, out.error_in_exec):
                if err is not None:
                    cell.outputs.append(
                        new_output("stream", name="stderr", text=repr(err))
                    )
        if captured.stdout:
            cell.outputs.append(
                new_output("stream", name="stdout", text=captured.stdout)
            )
        if captured.stderr:
            cell.outputs.append(
                new_output("stream", name="stderr", text=captured.stderr)
            )
        for output in captured.outputs:
            if hasattr(output, "data"):
                cell.outputs.append(
                    new_output("display_data", data=output.data, metadata=output.metadata)
                )
        return cell
