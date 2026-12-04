"""Drive the kubectl pane headless and save screenshots."""
from __future__ import annotations
import asyncio
from bcome_ui_mockup import BcomeUI


async def main() -> None:
    app = BcomeUI(None)
    async with app.run_test(size=(130, 44)) as pilot:
        await pilot.pause(1.2)
        await pilot.press("k"); await pilot.pause(0.3)
        assert app.console_tool == "kubectl" and app.console_scope.ns.name == "shop"
        app.save_screenshot("c1_open.svg", path=".")
        for line in ("get pods", "get pods | grep payments", "describe deploy/checkout"):
            await pilot.press(*line); await pilot.press("enter"); await pilot.pause(0.3)
        await pilot.press(*"get dep"); await pilot.pause(0.3); await pilot.press("tab"); await pilot.pause(0.1)
        assert app.main.query_one("#tin").value == "get deploy", app.main.query_one("#tin").value
        await pilot.press("enter"); await pilot.pause(0.3)
        pod = next(n for n in app.scope_resources() if n.kind == "po")
        await pilot.press(*f"logs -f {pod.name}"); await pilot.press("enter"); await pilot.pause(1.5)
        app.save_screenshot("c2_blocks.svg", path=".")
        assert app.following is not None
        await pilot.press(*"\\cd /demo-prod/shop"); await pilot.press("enter"); await pilot.pause(1.2)
        assert app.console_scope.env.name == "demo-prod" and app.following is None, (app.here.path, app.console_tool, app.following, app.main.query_one("#tin").value, app.sessions.get("kubectl:demo-dev", [])[-1].line)
        app.save_screenshot("c3_prod.svg", path=".")
        await pilot.press(*"rollout restart deploy/payments"); await pilot.press("enter"); await pilot.pause(0.3)
        app.save_screenshot("c4_confirm.svg", path=".")
        await pilot.press(*"demo-prod"); await pilot.press("enter"); await pilot.pause(0.3)
        await pilot.press(*"get pods"); await pilot.press("enter"); await pilot.pause(0.4)
        # click a linked line: the first pod row
        link = next(w for w in app.main.query(".out.link"))
        target = link.node
        await pilot.click(link); await pilot.pause(0.6)
        assert app.here is target, (app.here.path, target.path)
        app.save_screenshot("c5_followed_link.svg", path=".")
        await pilot.press("up"); await pilot.pause(0.1)
        assert app.main.query_one("#tin").value == "get pods"
        await pilot.press("escape"); await pilot.pause(0.2)
        assert app.console_tool == ""
        await pilot.press("k"); await pilot.pause(0.3)
        assert len(app.sessions["kubectl:demo-prod"]) == 2
        await pilot.press("escape", "escape", "escape", "escape"); await pilot.pause(0.5)
        await pilot.press("h"); await pilot.pause(0.2)
        await pilot.press(*"list"); await pilot.press("enter"); await pilot.pause(0.3)
        app.save_screenshot("c6_helm.svg", path=".")
        await pilot.press("escape", "q")
    print("ok")

asyncio.run(main())
