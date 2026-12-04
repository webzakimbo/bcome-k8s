"""Tunnels, the running list, the rds plugin, BELOW beside a pane, the chat, and quitting."""
from __future__ import annotations
import asyncio
from bcome_ui_mockup import BcomeUI


async def main() -> None:
    app = BcomeUI("/demo-dev/shop/app/checkout")
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause(1.2)
        await pilot.press("f"); await pilot.pause(1.4)
        assert len(app.tunnels) == 3 and app.slot == "running", (len(app.tunnels), app.slot)
        assert all(t.status == "up" for t in app.tunnels), [t.status for t in app.tunnels]
        app.save_screenshot("m1_running.svg", path=".")
        await pilot.press("escape"); await pilot.pause(0.2)
        assert app.slot == ""
        await pilot.press("colon"); await pilot.press(*"tunnel stop 2"); await pilot.press("enter"); await pilot.pause(0.2)
        assert [t.id for t in app.tunnels] == [1, 3]
        await pilot.press("enter"); await pilot.pause(0.4)   # into deploy/checkout
        await pilot.press("k"); await pilot.pause(0.3)
        assert app.slot == "console"
        pod = next(n for n in app.scope_resources() if n.kind == "po")
        await pilot.press(*f"port-forward svc/checkout 9000:8080"); await pilot.press("enter"); await pilot.pause(0.8)
        assert any(t.local == 9000 for t in app.tunnels)
        await pilot.press(*"exec -it x -- sh"); await pilot.press("enter"); await pilot.pause(0.3)
        # walk BELOW while the pane is open: click the narrow list, go into a pod
        await pilot.click("#table"); await pilot.press("down", "enter"); await pilot.pause(0.4)
        assert app.here.kind == "po" and app.console_tool == "kubectl", (app.here.path, app.console_tool)
        app.save_screenshot("m2_console_beside.svg", path=".")
        await pilot.press("escape"); await pilot.pause(0.2)
        await pilot.press("colon"); await pilot.press(*"cd /demo-dev/shop/app/payments"); await pilot.press("enter")
        await pilot.pause(1.0)
        await pilot.press("b"); await pilot.pause(1.0)
        assert any(t.local == 15432 for t in app.tunnels)
        await pilot.press("colon"); await pilot.press(*"cd /demo-staging/shop/app/checkout"); await pilot.press("enter")
        await pilot.pause(1.2)
        await pilot.press("ctrl+a"); await pilot.pause(0.2)
        await pilot.press(*"why is this unhealthy?"); await pilot.press("enter"); await pilot.pause(3.5)
        app.save_screenshot("m3_chat.svg", path=".")
        link = next(w for w in app.main.query(".chat-link"))
        await pilot.click(link); await pilot.pause(0.8)
        assert app.here is link.node, app.here.path
        assert app.chat_open
        await pilot.press("w"); await pilot.pause(0.3)
        app.save_screenshot("m4_running_and_chat.svg", path=".")
        await pilot.press("q"); await pilot.pause(0.2)
        assert app.is_running and app.quit_armed
        await pilot.press("q"); await pilot.pause(0.3)
    print("ok")

asyncio.run(main())
