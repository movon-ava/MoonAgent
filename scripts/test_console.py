"""Offline checks for SolverConsole markup safety (no network, no docker).

A tool result that contains rich markup (``[/dim]``, ``[bold]``) used to raise
``rich.errors.MarkupError`` inside ``TracingToolset.call_tool`` and abort the
whole solver run; these checks pin the escaping.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console  # noqa: E402

from backend.agents.solver import SolverConsole, _loop_break_warning  # noqa: E402

_checks = 0


def check(condition: bool, message: str) -> None:
    global _checks
    if not condition:
        raise AssertionError(message)
    _checks += 1
    print(f"  ok  {message}")


def _capture(module) -> tuple[io.StringIO, Console]:
    buf = io.StringIO()
    console = Console(file=buf, width=200, markup=True, highlight=False)
    module._console = console
    return buf, console


def main() -> int:
    import backend.agents.solver as solver_mod

    buf, _ = _capture(solver_mod)
    con = SolverConsole("e1-03/deepseek-v4.1-flash")

    payloads = [
        "[/dim] closing without opening",
        "[bold]never closed",
        "[/dim][/dim][red]x[/red]",
        "tools reference: [dim]cat /tools.txt[/dim]",
        "[INFO] plain brackets [1/3]",
    ]
    for text in payloads:
        con.tool_result("bash", text, 1)
        con.tool_call("bash", {"command": text}, 1)
        con.thinking(text)
        con.text(text)
    out = buf.getvalue()
    check("closing without opening" in out or "closingwithoutopening" in out.replace(" ", ""), "危险文本仍被打印")
    check(len(out) > len(payloads), "输出非空")

    # text() must not let markup pass through as styling
    buf2, _ = _capture(solver_mod)
    con2 = SolverConsole("x")
    con2.text("[bold]should not be bold[/bold]")
    plain = buf2.getvalue()
    check("should not be bold" in plain, "text() 内容保留")
    check("\x1b[1m" not in plain, "text() 里的标记没被当成样式")

    # the loop-break warning embeds plan text that can contain brackets
    class _Plan:
        revisions = 1

        def note_ruled_out(self, _item: str) -> bool:
            return True

        def render(self) -> str:
            return "HYPOTHESIS: [/dim] broken"

    warning = _loop_break_warning(_Plan(), "bash", {"command": "ls [x]"})
    check("RULED OUT" in warning or "PLAN" in warning, "loop break 警告含计划")

    print(f"\n{_checks} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
