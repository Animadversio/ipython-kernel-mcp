# ipython-kernel-mcp

An MCP server that exposes a persistent IPython kernel to Claude Code (and any other MCP client). Claude can execute Python interactively, inspect variables, and export the session as a Jupyter notebook.

Inspired by [GPT-Auto-Data-Analytics](https://github.com/Animadversio/GPT-Auto-Data-Analytics) — ported from OpenAI function-calling to the MCP standard.

## Why

- Variables and imports **persist** across tool calls — no need to re-run setup code
- Claude sees **plots as images** natively (no separate vision API needed)
- Sessions export cleanly to `.ipynb` / HTML / PDF
- Works with any MCP client, any OS

## Tools

| Tool | Description |
|------|-------------|
| `kernel_exec(code)` | Run Python, get stdout + rich outputs + images |
| `kernel_inspect(var_name)` | `repr()` of any variable |
| `kernel_list_vars()` | Show all variables and their types |
| `kernel_add_markdown(text)` | Insert a markdown note into the notebook |
| `kernel_restart()` | Clear all state |
| `kernel_save_notebook(path, save_html, save_pdf)` | Export session as `.ipynb` |

## Installation

```bash
git clone https://github.com/Animadversio/ipython-kernel-mcp.git
cd ipython-kernel-mcp
pip install -e .
```

Or with uv (recommended):
```bash
uv pip install -e .
```

## Connecting to Claude Code

Add to your Claude Code MCP config (`~/.claude/mcp_servers.json` or via `claude mcp add`):

```json
{
  "mcpServers": {
    "ipython-kernel": {
      "command": "ipython-kernel-mcp",
      "args": []
    }
  }
}
```

Or if using `uv` / without installing globally:
```json
{
  "mcpServers": {
    "ipython-kernel": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/ipython-kernel-mcp", "ipython-kernel-mcp"]
    }
  }
}
```

Then restart Claude Code. The tools appear as `mcp__ipython-kernel__kernel_exec` etc.

## Example session

```
You: Load the CSV at ~/data/results.csv and show me a summary
Claude: [calls kernel_exec] → imports pandas, loads df, prints df.describe()
Claude: [calls kernel_exec] → plots a histogram, returns image
Claude: [calls kernel_add_markdown] → "## Distribution Analysis"
Claude: [calls kernel_save_notebook("analysis.ipynb", save_html=True)]
```

## Using with a specific Python environment

To use a specific conda env or virtualenv, point to that env's Python:

```json
{
  "mcpServers": {
    "ipython-kernel": {
      "command": "/path/to/your/env/bin/ipython-kernel-mcp"
    }
  }
}
```

Or with conda:
```json
{
  "mcpServers": {
    "ipython-kernel": {
      "command": "conda",
      "args": ["run", "-n", "myenv", "ipython-kernel-mcp"]
    }
  }
}
```

## Requirements

- Python >= 3.10
- `mcp[cli]`, `ipython`, `nbformat`, `nbconvert`, `pillow`
