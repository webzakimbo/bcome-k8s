"""Headless walk through the mock-up: each proposal opens and does what it says."""
from __future__ import annotations

import asyncio
import sys

from bcome_app_mockup import BcomeApp, BlockView, Console

FAILS: list[str] = []


def check(what: str, ok: bool) -> None:
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


async def main() -> None:
    app = BcomeApp("/demo-prod/shop")
    async with app.run_test(size=(160, 48)) as pilot:
        await pilot.pause(0.3)
        check("starts at the place, protected band", app.place.path == "/demo-prod/shop" and app.query_one("#top").has_class("protected"))
        await pilot.press("space")
        await pilot.pause(0.2)
        check("space opens the grouped menu", type(app.screen).__name__ == "MenuScreen")
        opts = app.screen.query_one("OptionList")
        labels = [str(opts.get_option_at_index(i).prompt) for i in range(opts.option_count)]
        check("menu has group headings", any(l.startswith("NAVIGATE") for l in labels) and any(l.startswith("ORDERS") for l in labels))
        for ch in "stat":
            await pilot.press(ch)
        await pilot.pause(0.1)
        await pilot.press("enter")
        await pilot.pause(0.3)
        check("filter + enter runs status into the Output tab", len(app.query(BlockView)) == 1)
        app.go(app.find("/demo-prod/shop/app/checkout"))
        await pilot.pause(0.2)
        app.go(app.find("/demo-prod/shop/deploy/checkout"))
        await pilot.pause(0.2)
        check("a resource shows YAML/Describe tabs", app.query_one("#place-tabs").get_tab("t-yaml").display)
        app.action_key_cmd("restart")
        await pilot.pause(0.2)
        check("protected change asks by name", type(app.screen).__name__ == "ConfirmScreen")
        for ch in "demo-prod":
            await pilot.press({"-": "minus"}.get(ch, ch))
        await pilot.press("enter")
        await pilot.pause(0.3)
        check("confirmed change adds a block", "restart" in app.query(BlockView).last().block.line)
        app.action_key_cmd("scale")
        await pilot.pause(0.2)
        check("scale opens a form", type(app.screen).__name__ == "FormScreen")
        await pilot.press("escape")
        await pilot.pause(0.1)
        await pilot.press("slash")
        await pilot.pause(0.2)
        for ch in "payments":
            await pilot.press(ch)
        await pilot.pause(0.1)
        await pilot.press("enter")
        await pilot.pause(0.3)
        check("go to by name", "payments" in app.place.path)
        app.go(app.find("/demo-prod/shop"))
        await pilot.pause(0.2)
        await pilot.press("m")
        await pilot.press("m")
        await pilot.pause(0.1)
        check("m selects rows, chip shows", len(app.selection) == 2 and "2 selected" in str(app.query_one("#top").render()))
        app.action_clear_selection()
        app.action_key_cmd("logs")
        await pilot.pause(0.2)
        await pilot.press("enter")  # the form's defaults
        await pilot.pause(1.6)
        check("logs open a following tab", any(r[0] == "logs" for r in app.running))
        app.action_key_cmd("kubectl")
        await pilot.pause(0.4)
        consoles = list(app.query(Console))
        check("k opens a kubectl console", len(consoles) == 1)
        consoles[0].query_one(".console-line").value = "get pods"
        await consoles[0].query_one(".console-line").action_submit()
        await pilot.pause(0.2)
        check("console answers", "NAME" in "\n".join(s.text for s in consoles[0].query_one("RichLog").lines))
        app.go(app.find("/demo-staging/shop"))
        await pilot.pause(0.2)
        check("expired session offers log in", "Log in" in str(app.query_one("#below-title").render()))
        app.action_login()
        await pilot.pause(4.5)
        check("log in clears it", "demo-staging" not in app.expired)
        app.run_cmdline("guide")
        await pilot.pause(1.0)
        check("guide opens in a tab", any(r[0] == "guide" for r in app.running))
        app.run_cmdline("leave")
        await pilot.pause(0.2)
        check("leave says what will stop", type(app.screen).__name__ == "AskScreen")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "all ok")
    sys.exit(1 if FAILS else 0)


asyncio.run(main())
