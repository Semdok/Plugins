"""Solo Summer 1 driving using visible road colors and the game HUD."""
import io
import os
import re
import time
import tempfile
import json
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

SITE = "https://www.kodub.com/apps/polytrack"
ROAD = [(95,112,132),(69,85,103),(114,130,148)]


def retry(operation):
    for attempt in range(40):
        try:
            return operation()
        except PermissionError:
            if attempt == 39:
                raise
            time.sleep(.01)


def publish(path, data):
    temp=path.with_suffix(".tmp")
    temp.write_bytes(data)
    retry(lambda:temp.replace(path))


class GameLink:
    """An optional, local file exchange with a dedicated single-game browser."""
    def __init__(self, folder):
        self.folder=folder
        self.sequence=0
        self.url=SITE
        self.keyboard=self

    def send(self, kind, value=None):
        self.sequence+=1
        name=str(self.sequence)
        publish(self.folder/(name+".request"),json.dumps([kind,value]).encode())
        reply=self.folder/(name+".reply")
        stop=time.monotonic()+15
        while not reply.exists():
            if time.monotonic()>stop:
                raise TimeoutError("Browser companion did not respond")
            time.sleep(.004)
        data=retry(reply.read_bytes)
        retry(reply.unlink)
        return data

    def screenshot(self,path=None):
        data=self.send("screen")
        if path:
            path.write_bytes(data)
        return data

    def wait_for_timeout(self, ms):
        time.sleep(ms/1000)

    def press(self,key):
        self.send("press",key)

    def down(self,key):
        self.send("down",key)

    def up(self,key):
        self.send("up",key)


def center(im, y):
    runs = []
    for x in range(0, 960, 3):
        r,g,b = im.getpixel((x,y))
        if any(abs(r-a)<9 and abs(g-c)<9 and abs(b-d)<9 for a,c,d in ROAD):
            if not runs or x-runs[-1][-1]>9:
                runs.append([])
            runs[-1].append(x)
    best = max(runs,key=len,default=[])
    return (best[0]+best[-1])/2-480 if len(best)>9 else None


def race(options, cancel):
    folder = Path(os.getenv("HOME") or Path.home()) / "Semdok-Races" / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    def stage(label):
        (folder/"status.txt").write_text(label)
    if options.get("companion"):
        link=GameLink(Path(options["companion"]))
        stage("Semdok connected")
        try:
            return drive(link,None,options["seconds"],cancel,folder)
        finally:
            link.send("close")
    stage("Launching browser")
    with tempfile.TemporaryDirectory(prefix="solo-") as profile, sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(profile,channel=options["browser"],headless=True,chromium_sandbox=True,timeout=18000,
            viewport={"width":960,"height":600},accept_downloads=False,
            env={k:v for k,v in os.environ.items() if k!="SEMDOK_NITROGEN_TOKEN"})
        try:
            page=browser.pages[0]
            stage("Opening game")
            page.set_default_timeout(6000)
            page.goto(SITE,wait_until="domcontentloaded",timeout=35000)
            stage("Waiting for track")
            frame=page.frame(url=re.compile(r"https://app-polytrack\.kodub\.com/.*"))
            if not frame:
                raise RuntimeError("Kodub game frame missing")
            frame.get_by_text("Summer 1",exact=True).first.wait_for(timeout=40000)
            stage("Driving")
            page.wait_for_timeout(600)
            page.mouse.click(480,420)
            return drive(page,frame,options["seconds"],cancel,folder)
        finally:
            browser.close()


def steer(checkpoint, elapsed, speed, visual_turn, fired):
    """Return direction, speed target and optional one-time key hold in milliseconds."""
    if checkpoint == 2:
        if not fired and speed < 103:
            return 0, 190, None
        if elapsed < 7.5:
            if fired:
                return 0, 275, None
            fired.add("bank")
            return 1, 275, 4790
        return visual_turn, 135, None

    if checkpoint == 1:
        # Change lanes twice around the staggered barriers.
        steps = ((5.85, 0, 130, None), (7.12, 1, 133, 420),
                 (9.15, -1, 135, 436), (10.48, -1, 135, 431),
                 (11.8, 1, 135, 410))
    elif checkpoint == 3:
        # Keep straight through the jump, then turn onto the finish approach.
        steps = ((3.1, 0, 139, None), (12.15, 0, 98, None),
                 (13.7, 1, 109, 1230), (17.4, 0, 93, None))
    else:
        return visual_turn, 83, None

    for end, direction, target, duration in steps:
        if elapsed < end:
            if duration is None or end in fired:
                return 0, target, None
            fired.add(end)
            return direction, target, duration
    return visual_turn, 96 if checkpoint == 1 else 92, None


def drive(page, frame, seconds, cancel, folder):
    start=time.monotonic()
    held=set()
    count=presses=checkpoint=retries=0
    last=-2
    previous=0
    lost=0
    since=start
    fired=set()
    status="Time limit reached"
    log=(folder/"drive.txt").open("w",encoding="utf8",buffering=1)
    while not cancel.is_set() and time.monotonic()-start < seconds:
        if frame and (not page.url.startswith(SITE) or frame.is_detached() or not frame.url.startswith("https://app-polytrack.kodub.com/")):
            raise RuntimeError("Game page changed")
        hud=frame.locator("body").inner_text(timeout=2000) if frame else page.send("hud").decode()
        now=time.monotonic()
        t=now-start
        speed=re.search(r"(\d+)\s*km/h",hud)
        speed=int(speed[1]) if speed else 0
        match=re.search(r"([0-3])/3",hud)
        raw=page.screenshot()
        if match and int(match[1])>checkpoint:
            checkpoint=int(match[1])
            since=now
            fired=set()
            retries=0
            (folder/f"checkpoint{checkpoint}.png").write_bytes(raw)
            print("checkpoint",checkpoint,t,hud[:300],file=log)
        if checkpoint==3 and ("new record" in hud.lower() or "personal best" in hud.lower() or "finished" in hud.lower()):
            page.wait_for_timeout(1300)
            status="Finish screen after three checkpoints"
            break
        im=Image.open(io.BytesIO(raw)).convert("RGB")
        near,far=center(im,345),center(im,321)
        if near is not None and far is not None and abs(near-far)>170:
            far=near
        d=(near or 0)*.55+(far if far is not None else near or 0)*.45
        elapsed=now-since
        count+=1
        lost=lost+1 if near is None else 0
        if t-last>=1:
            last=t
            (folder/f"race{count:04}.png").write_bytes(raw)
        if checkpoint==3 and count%4==0:
            (folder/"last-hud.txt").write_text(hud,encoding="utf8")
        if elapsed>4 and (lost>7 or speed<9 or elapsed>27):
            for k in held:
                page.keyboard.up(k)
            held.clear()
            page.keyboard.press("r")
            presses+=1
            since=now
            fired=set()
            lost=0
            retries+=1
            previous=0
            print("reset",checkpoint,retries,t,file=log)
            page.wait_for_timeout(350)
            continue
        error=d+.65*(d-previous)
        previous=d
        turn=1 if error>38 else -1 if error< -38 else 0
        turn,goal,pulse=steer(checkpoint,elapsed,speed,turn,fired)
        keys=set()
        if speed<goal:keys.add("ArrowUp")
        if speed>goal+18:keys.add("ArrowDown")
        if turn:keys.add("ArrowRight" if turn>0 else "ArrowLeft")
        print(count,round(t,2),checkpoint,speed,near,far,turn,file=log)
        for k in held-keys:page.keyboard.up(k)
        for k in keys-held:
            page.keyboard.down(k)
            presses+=1
        held=keys
        page.wait_for_timeout(pulse or (125 if turn and abs(error)>105 else 85 if turn else 28))
        for k in keys & {"ArrowLeft","ArrowRight"}:
            page.keyboard.up(k)
            held=held-{k}
    for k in held:page.keyboard.up(k)
    page.screenshot(path=folder/"result.png")
    print((frame.locator("body").inner_text() if frame else page.send("hud").decode())[:650],file=log)
    log.close()
    return dict(status=f"{status}. {checkpoint}/3 checkpoints. Evidence: {folder}",frames=count,presses=presses,score=-1)
