"""Replay the Winter Chaos event using MaaFramework and a disconnected controller.

Run from the project root with python/python.exe tests/verify_current_event.py.
Importing verify_pipeline also runs the shared checks. No emulator is connected.
"""
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_pipeline as base


@lru_cache(maxsize=None)
def sample(name):
    if name == "idle":
        return base.fixture("idle")
    if name in ("lower", "lower-on"):
        # The lower switch is the only region that moves between these layouts.
        image = sample("stage").copy()
        image[618:709, 858:1190] = base.fixture("winter-chaos/" + name)[618:709, 858:1190]
        return image
    if name.startswith("missing-"):
        # Remove one signal at a time. A remaining button must not cause a click.
        source, region = {
            "missing-price": ("ticket-max", (753, 224, 781, 257)),
            "missing-fuel": ("ticket-max", (719, 224, 750, 257)),
            "missing-event": ("ticket", (218, 467, 687, 514)),
            "missing-title": ("card", (262, 427, 497, 495)),
            "missing-balance": ("panel", (735, 553, 789, 583)),
            "missing-prompt": ("prompt", (303, 273, 966, 364)),
        }[name]
        image = sample(source).copy()
        x1, y1, x2, y2 = region
        image[y1:y2, x1:x2] = 0
        return image
    return base.fixture("winter-chaos/" + name)


# Hit boxes on the 1280 x 720 controller. Keep the real, randomized click points.
BUTTONS = {
    "banner": (1140, 489, 1200, 520), "go": (908, 481, 978, 529),
    "brief": (168, 484, 278, 525), "claim": (1028, 90, 1178, 138),
    "items": (503, 152, 774, 244), "back": (37, 26, 160, 69),
    "deploy": (901, 561, 1043, 617), "normal": (84, 115, 182, 155),
    "hard": (85, 173, 183, 210), "first": (101, 583, 211, 639),
    "tickets": (1118, 22, 1161, 60), "card": (72, 313, 207, 364),
    "max": (961, 406, 1044, 450), "buy": (803, 511, 959, 562),
    "cancel": (398, 422, 553, 480), "close": (1005, 120, 1054, 168),
    "upper": (1072, 629, 1147, 663), "lower": (1103, 660, 1178, 693),
    "open": (796, 569, 874, 635), "minus": (215, 537, 288, 589),
    "start": (944, 535, 1082, 590), "bonus": (735, 422, 875, 476),
    "settle": (157, 58, 308, 117), "dismiss": (606, 50, 674, 100),
    "home": (182, 20, 255, 77),
}


class EventScreen(base.CustomController):
    def connect(self): return True
    def request_uuid(self): return "offline-current-event"
    def get_features(self): return 0

    def reset(self, frames):
        self.frames = frames
        self.index = 0
        self.errors = []

    def screencap(self):
        return sample(self.frames[self.index][0]).copy()

    def click(self, x, y):
        name, button = self.frames[self.index]
        if button is not None:
            left, top, right, bottom = BUTTONS[button]
            if left <= x <= right and top <= y <= bottom:
                self.index += 1
                return True
        self.errors.append((name, button, x, y))
        return False


class VerifyEvent(base.CustomAction):
    failure = None

    def run(self, ctx, argv):
        try:
            fast = {key: dict(pre_delay=0, post_delay=0, rate_limit=0,
                               pre_wait_freezes=0, post_wait_freezes=0, timeout=650)
                    for key in base.all_nodes}

            def replay(entry, steps, final="home", success=True):
                screen.reset(steps + [(final, None)])
                task = ctx.run_task("当期活动_" + entry, fast)
                assert not screen.errors, screen.errors
                assert screen.index == len(steps), (entry, screen.frames[screen.index])
                assert task and bool(task.status.succeeded) == success, (entry, final)

            def check(image, node, hit):
                result = ctx.run_recognition("当期活动_" + node, sample(image))
                assert result and result.hit == hit, (image, node, hit)

            for image, node, hit in [
                ("hard", "确认困难模式", True), ("challenge", "确认困难模式", False),
                ("normal", "确认困难模式", False), ("hard-end", "困难首关", False),
                ("stage", "扫荡未解锁", False), ("locked-sweep", "扫荡已解锁", False),
                ("other-stage", "首关详情", False), ("other-stage", "核对每次消耗", False),
                ("ticket-max", "兑换完成", False), ("exchange", "兑换完成", True),
                ("missing-price", "核对燃料单价", False), ("missing-fuel", "核对燃料单价", False),
                ("stage", "开启双倍", True), ("bonus", "开启双倍", False),
                ("lower", "开启下方双倍", True), ("lower-on", "开启下方双倍", False),
                ("no-bonus", "有剩余加成", False), ("over", "确认扫荡", False),
                ("empty", "确认扫荡", False), ("panel", "确认扫荡", True),
                ("settled", "扫荡面板", False), ("panel", "扫荡结算", False),
            ]:
                check(image, node, hit)
            print("PASS: event mode, stage, locks, switch positions and sweep balance", flush=True)

            route = [("brief-clear", "deploy"), ("challenge", "normal"),
                     ("normal", "hard"), ("hard", "first"), ("stage", "tickets")]
            stop = [("empty", "dismiss"), ("no-bonus", "home")]
            claim = [("claim", "claim"), ("received", "items")]
            replay("入口", [("home", "banner"), ("card", "go"), ("brief-red", "brief")]
                   + claim + claim + [("claimed", "back")] + route + [
                       ("exchange", "card"), ("ticket", "max"), ("ticket-max", "buy"),
                       ("received", "items"), ("low-fuel", "back"), ("stage", "upper"),
                       ("bonus", "open"), ("over", "minus"), ("panel", "start"),
                       ("prompt", "bonus"), ("settled", "settle"), ("no-bonus", "open"),
                       ("panel", "start"), ("settled", "settle"), ("no-bonus", "open"),
                   ] + stop)
            print("PASS: chained rewards, fuel exchange, bonus and regular sweeps, return home", flush=True)

            replay("入口", [("idle", "dismiss"), ("home", "banner"), ("home", "banner"), ("card", "go")]
                   + route + [("low-fuel", "back"), ("no-bonus", "open")] + stop)
            replay("购买入场券", [("ticket-max", "buy"), ("insufficient", "cancel"),
                                 ("ticket", "close"), ("low-fuel", "back"),
                                 ("no-bonus", "open")] + stop)
            replay("首关详情", [("lower", "lower"), ("lower-on", "open")] + stop)
            replay("复位关卡列表", [("hard-end", "normal"), ("normal", "hard"),
                                    ("normal", "hard"), ("hard", "first"),
                                    ("locked-sweep", "home")])
            replay("复位关卡列表", [("challenge", "normal"), ("locked-mode", "home")])
            print("PASS: idle, no red dot, low fuel, canceled replenishment, lower switch, bounded retries, locks", flush=True)

            replay("困难模式", [("normal", "hard"), ("normal", "hard")], "normal", False)
            replay("三载同途", [("home", "banner")], "missing-title", False)
            replay("商店首格入场券", [("exchange", "card")], "missing-event", False)
            replay("购票数量最大", [("ticket", "max")], "missing-price", False)
            replay("打开扫荡", [("bonus", "open")], "missing-balance", False)
            replay("确认扫荡", [("panel", "start")], "missing-prompt", False)
            print("PASS: unconfirmed mode, event, unit price, balance or bonus stops safely", flush=True)
            return True
        except Exception:
            self.failure = base.traceback.format_exc()
            print(self.failure, flush=True)
            return False


screen = EventScreen()
screen.reset([("home", None)])
assert screen.post_connection().wait().succeeded
tasker = base.Tasker()
tasker.bind(base.res, screen)
verify = VerifyEvent()
base.res.register_custom_action("VerifyEvent", verify)
job = tasker.post_task("__event", {"__event": {"action": "Custom", "custom_action": "VerifyEvent"}})
started = base.time.monotonic()
while not job.done and base.time.monotonic() - started < 90:
    base.time.sleep(.1)
if not job.done:
    tasker.post_stop().wait()
    raise RuntimeError("Event regression timed out")
assert not verify.failure and job.succeeded
print("All current-event regression tests passed.", flush=True)
