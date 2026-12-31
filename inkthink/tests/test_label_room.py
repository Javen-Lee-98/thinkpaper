import json
import math
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import label_room
import pages
import prompt
import stitch
from tools import label_audit
from tests.test_stitch import fixture, glyph, make_plan
from tests.test_zoom_block import group

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server as ts  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "label_room.json"


def erase(strokes, t=50000):
    for s in strokes:
        s["erasedAt"] = t
    return strokes


def dense_page():
    rows = []
    for i in range(142):
        x, y = 130 + (i%14)*49, 120 + (i//14)*60
        row = []
        for j in range(5):
            pts = [[x+j*5+2*math.sin(k*.4), y+k, .5, k] for k in range(25)]
            row.append(dict(id=f"s{i}-{j}", w=2.1, t0=i*20000+j*200, pts=pts))
        rows.append(row)
    page, groups, _ = fixture(rows)
    crop = dict(x0=0, y0=0, w=1200, h=800, scale=.28)
    for g in groups:
        g["bbox"] = [math.floor(v+.5) for v in g["bbox"]]
    return page, groups, crop


class PlacementTest(unittest.TestCase):
    def test_shared_fixture_and_independent_ink_pixels(self):
        for c in json.loads(FIXTURE.read_text("utf-8")):
            with self.subTest(c["name"]):
                placed = label_room.layout(c["groups"], c["strokes"], c["blue"], c["crop"])
                self.assertEqual(placed, c["expected"])
                self.check_clear(placed,c["strokes"],c["blue"],c["crop"])

    def check_clear(self, placed, strokes, blue, crop):
        # 独立栅格化线段和圆端，不用放号器自己的占用图证明它没有压笔。
        w,h,sc = crop["w"],crop["h"],crop["scale"]
        mask = Image.new("L",(w,h))
        draw = ImageDraw.Draw(mask)
        for st in strokes:
            if st.get("erasedAt"):
                continue
            pts = [((p[0]-crop["x0"])*sc,(p[1]-crop["y0"])*sc) for p in st["pts"]]
            for i, (x,y) in enumerate(pts):
                a = st["pts"][max(0,i-1)]
                r = (st["w"]*(.45+.9*((st["pts"][i][2]+a[2])/2))*sc)/2+1
                draw.ellipse((x-r,y-r,x+r,y+r),fill=1)
                if i:
                    draw.line((pts[i-1],(x,y)),fill=1,width=max(1,round(2*r)))
        for box in blue:
            draw.rectangle(label_room.pixels(box,crop),fill=1)
        for p in placed:
            l,t,r,b = p["box"]
            self.assertTrue(0<=l<=r<w and 0<=t<=b<h)
            self.assertIsNone(mask.crop((l,t,r+1,b+1)).getbbox(),p)
            draw.rectangle(p["box"],fill=1)

    def test_dense_performance_and_no_overlap_both_engines(self):
        page,groups,crop = dense_page()
        times = []
        for _ in range(5):
            start = time.perf_counter()
            placed = label_room.layout(groups,page["strokes"],[],crop)
            times.append((time.perf_counter()-start)*1000)
        self.check_clear(placed,page["strokes"],[],crop)
        node = subprocess.run(["node",str(Path(__file__).with_name("test_label_room.mjs")),"--bench"],
                              input=json.dumps([groups,page["strokes"],[],crop]),text=True,
                              capture_output=True,check=True)
        result = json.loads(node.stdout)
        self.assertEqual(result["placed"],placed)
        print(f"LABEL 142 groups, 1200 px: Python {median(times):.2f} ms; Node {result['ms']:.2f} ms")
        self.assertLess(max(median(times),result["ms"]),100)

    def test_overview_rules_and_lasso(self):
        rows = [glyph(str(i),t,x,y,28,red) for i,(x,y,t,red) in enumerate([
            (100,150,10,False),(100,200,500,False),(100,250,800,True),
            (1050,150,600,False),(1050,200,3000,False)])]
        plan = make_plan(rows,since=2000)
        self.assertEqual(set(plan["overview_labels"]),{"g1","g3","g4","g5"})
        page, groups, mine = fixture(rows)
        for g in groups:
            g["inSel"] = g["id"] == "g3"
        only = stitch.plan(page,groups,mine,dict(x0=0,y0=0,scale=.25),2000,True)
        self.assertEqual(only["label_scope"],["g3"])
        self.assertEqual(only["overview_labels"],["g3"])
        for g in groups:
            g["answered"] = True
        answered = stitch.plan(page,groups,mine,dict(x0=0,y0=0,scale=.25),2000)
        self.assertNotIn("g3", answered["overview_labels"])

    def test_fractional_overview_origin_erased_ink_and_local_scope(self):
        rows = [glyph("a", 100, 100, 100, 30), glyph("b", 400, 130, 145, 30, True),
                glyph("c", 900, 500, 140, 30)]
        page, groups, mine = fixture(rows)
        for g in groups:
            g["inSel"] = g["id"] == "g2"
        page["strokes"].append(dict(id="erased", erasedAt=20, w=8, pts=[[-20,35,.5,0],[20,35,.5,10]]))
        crop = dict(x0=-31.5, y0=10.75, scale=.5, x1=550, y1=242, w=291, h=116)
        saved = dict(crop, y0=10.8)
        meta = dict(crop=saved, sel={k: crop[k] for k in ("x0", "y0", "x1", "y1")})
        self.assertEqual(label_room.image_crop(meta), crop)
        self.assertEqual(meta["crop"]["y0"], 10.8)
        plan = stitch.plan(page, groups, mine, crop, 0, True)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            src = d/"crop.jpg"
            Image.new("RGB", (291,116), "purple").save(src)
            original = src.read_bytes()
            from unittest.mock import patch
            with patch.object(pages, "render_page", wraps=pages.render_page) as render:
                plan = stitch.render(plan, d, crop, page, groups, mine, 300, None, [])
            self.assertEqual(src.read_bytes(), original)
            self.assertEqual(len(render.call_args_list), 1+len(plan["tiles"]))
            for call in render.call_args_list:
                self.assertEqual([g["id"] for g in call.args[4]], ["g2"])
            with Image.open(d/"overview.png") as im:
                self.assertEqual(im.size, (291,116))
                self.assertEqual(im.getpixel((15,12)), (195,195,195))
                self.assertEqual(im.getpixel((15,4)), (255,255,255))
            details = prompt.stitch_lines(plan,str(src),"")[1]
            self.assertTrue(all("没标编号" not in line for line in details))
            self.assertIn("局部图 R1 里有 g2", prompt.missing_labels(["g2"], "总览图", plan["tiles"])[0])

    def test_small_page_and_missing_message(self):
        c = json.loads(FIXTURE.read_text("utf-8"))[0]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d)/"page.png"
            missing = pages.render_page(dict(strokes=c["strokes"]),str(f),150,None,c["groups"],1,
                                        [-25,-10,155,90],blank=True,pixel_size=(180,100))
            self.assertEqual(missing,[])
            with Image.open(f) as image:
                for p in c["expected"]:
                    l,t,r,b = p["box"]
                    colors = image.crop((l,t,r+1,b+1)).getcolors(1000)
                    self.assertTrue(any(rgb == (138,)*3 for _,rgb in colors))
            full = json.loads(FIXTURE.read_text("utf-8"))[2]
            strokes = [dict(s, pts=[[*p, 0] for p in s["pts"]]) for s in full["strokes"]]
            blocked = pages.render_page(dict(strokes=strokes), str(f), 24, None, full["groups"], 1,
                                        [0, 0, 38, 24], blank=True, pixel_size=(38,24))
            self.assertEqual(blocked, ["g7"])
        g = dict(id="g7",bbox=[16,7,23,16],n=1,t0=1,t1=2,inSel=True)
        text = prompt.build_message(dict(groups=[g],label_missing=blocked),{"crop":"crop.jpg"},"page","","sub")
        self.assertIn("这张图上没标编号的组：g7",text)
        self.assertGreaterEqual(text.count("g7"),2)

    def test_reversed_blue_box_is_skipped_not_an_error(self):
        # 真实的一页上有条旧插入符存坏了，排版框宽度是负数；放号不能因此报错，和平板的 fill 一样跳过它。
        c = json.loads(FIXTURE.read_text("utf-8"))[0]
        crop = dict(c["crop"])
        normal = label_room.layout(c["groups"], c["strokes"], [], crop)
        bad = [[c["groups"][0]["bbox"][2], c["groups"][0]["bbox"][1], c["groups"][0]["bbox"][2] - 41, c["groups"][0]["bbox"][3]]]
        self.assertEqual(label_room.layout(c["groups"], c["strokes"], bad, crop), normal)


class ErasedGroupTest(unittest.TestCase):
    """整组擦光的组不画号、不算没标上；只擦了一部分的照旧标（2026-12-10 乙的第 6 条，暂定）。"""

    def test_fully_erased_rule(self):
        self.assertTrue(pages.fully_erased(dict(n=2, erased=2)))
        self.assertTrue(pages.fully_erased(dict(n=2, erased=3)))
        self.assertFalse(pages.fully_erased(dict(n=2, erased=1)))
        self.assertFalse(pages.fully_erased(dict(n=0, erased=0)))
        self.assertFalse(pages.fully_erased(dict(id="P1", bbox=[0, 0, 1, 1])))  # P 框、s 号没有笔数

    def render(self, page, groups, path):
        calls, real = [], label_room.layout

        def spy(*args, **kwargs):
            placed = real(*args, **kwargs)
            calls.append(([g["id"] for g in args[0]], [p["id"] for p in placed]))
            return placed
        with patch.object(label_room, "layout", spy):
            missing = pages.render_page(page, str(path), 700, None, groups, 1, [40, 50, 400, 200],
                                        blank=True, pixel_size=(360, 150))
        return missing, calls

    def test_fully_erased_group_gets_no_label_and_is_not_missing(self):
        # g1 擦光、在图里；g2 只擦了一笔；g3 没擦；g4 擦光、在图外（交上来的组里有它，标的话放不下）。
        rows = [glyph("a", 100, 100, 100, 30), glyph("b", 5000, 200, 100, 30),
                glyph("c", 9000, 300, 100, 30), glyph("d", 13000, 100, 600, 30)]
        erase(rows[0])
        erase(rows[1][1:])
        erase(rows[3])
        groups = [group(i, ss) for i, ss in enumerate(rows, 1)]
        for g, ss in zip(groups, rows):
            g["erased"] = sum(1 for s in ss if s.get("erasedAt"))
        page = dict(strokes=sum(rows, []))
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            missing, calls = self.render(page, groups, d / "all.png")
            self.assertEqual(missing, [])
            self.assertEqual(calls, [(["g2", "g3"], ["g2", "g3"])])
            # 图上也没有擦光的组的号：和压根不交 g1、g4 画出来的一模一样
            self.render(page, groups[1:3], d / "live.png")
            with Image.open(d / "all.png") as a, Image.open(d / "live.png") as b:
                self.assertEqual(a.tobytes(), b.tobytes())
            # 前提：g1、g4 没擦光时，g1 会标上、g4 放不下进 missing（上面那几项不是白过的）
            for g in (groups[0], groups[3]):
                g["erased"] -= 1
            missing, calls = self.render(page, groups, d / "partial.png")
            self.assertEqual(missing, ["g4"])
            self.assertEqual(calls[0][0], ["g1", "g2", "g3", "g4"])
            self.assertIn("g1", calls[0][1])

    def test_stitch_overview_does_not_count_fully_erased_group_as_missing(self):
        rows = [glyph(str(i), t, x, y, 28, red) for i, (x, y, t, red) in enumerate([
            (100, 150, 10, False), (100, 200, 500, False), (100, 250, 800, True),
            (1050, 150, 600, False), (1050, 200, 3000, False)])]
        erase(rows[1])
        erase(rows[2][1:])
        page, groups, mine = fixture(rows)
        groups[1]["erased"], groups[2]["erased"] = 2, 1
        self.assertNotIn("g2", mine)
        crop = dict(x0=0, y0=0, scale=.25, x1=1200, y1=320)
        plan = stitch.plan(page, groups, mine, crop, 2000)
        self.assertIsNotNone(plan)
        self.assertEqual(plan["label_scope"], ["g1", "g3", "g4", "g5"])
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            Image.new("RGB", (300, 80), "white").save(d / "crop.jpg")
            plan = stitch.render(plan, d, crop, page, groups, mine, 400, None, [])
            details = prompt.stitch_lines(plan, str(d / "crop.jpg"), "")[1]
        self.assertNotIn("g2", plan["label_missing"])
        self.assertEqual([line for line in details if "没标编号" in line and "g2" in line], [])

    def test_submission_drops_fully_erased_from_tablet_missing(self):
        # 旧页面还会把擦光的组报成没标上；服务只认还有笔的组。书写过程里照旧有它。
        req = dict(ts.send_payload(), label_missing=["g1", "g2", "g3"])
        self.assertEqual([pages.fully_erased(g) for g in req["groups"]], [False, False, True])
        with tempfile.TemporaryDirectory() as tmp:
            app = ts.make_app(tmp)
            with patch.object(ts.server.recognize, "AVAILABLE", False):
                sub_id, text = app.save_submission(req)
            meta = json.loads((app.data / "submissions" / sub_id / "meta.json").read_text("utf-8"))
        self.assertEqual(meta["label_missing"], ["g1", "g2"])
        line, = [line for line in text.splitlines() if "没标编号的组" in line]
        self.assertIn("g2", line)
        self.assertNotIn("g3", line)
        self.assertIn("g3", text.replace(line, ""))


class AuditTest(unittest.TestCase):
    def test_historical_reads_density_and_read_only_cli(self):
        page,groups,crop = dense_page()
        for g in groups:
            g["inSel"] = True
            g["reco"] = ["ONDEVICE"]
            g["ocr"] = "QQQQ"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root/"data"
            page["reads"] = [dict(req=sid,anchor="g1",text="PRIVATE",t=3) for sid in ("first","second","unrelated")]
            page_file = data/"notebooks"/"p.json"
            page_file.parent.mkdir(parents=True)
            page_file.write_text(json.dumps(page),"utf-8")
            dirs = []
            for sid in ("first","second"):
                d = data/"submissions"/sid
                d.mkdir(parents=True)
                dirs.append(d)
                meta = dict(id=sid,groups=groups,crop=crop,page_size=dict(w=4000,margin=380,h=3000))
                (d/"meta.json").write_text(json.dumps(meta),"utf-8")
                Image.new("RGB",(1200,800),"white").save(d/"crop.jpg")
            before = {p:p.read_bytes() for p in data.rglob("*") if p.is_file()}
            out = root/"report"
            label_audit.main([*map(str,dirs),str(dirs[0]),"--page",str(page_file),"--out-dir",str(out)])
            report = (out/"label_audit.json").read_text("utf-8")
            for secret in ("PRIVATE","ONDEVICE","QQQQ"):
                self.assertNotIn(secret,report)
            obj = json.loads(report)
            first,second = obj["投递统计"]
            old,new = first["旧画法"],first["新画法"]
            self.assertEqual((old["因放不下未标"],new["压笔组数"],new["组号重叠对数"]),(0,0,0))
            self.assertGreater(old["压笔组数"],0)
            self.assertGreater(old["组号重叠对数"],0)
            self.assertGreater(new["因放不下未标"],0)
            self.assertEqual(first["本轮读法"]["分识别器"]["ocr"]["低于0.3占比"], 1)
            self.assertEqual(first["本轮读法"]["组数"],1)
            self.assertEqual(first["本轮读法"]["中位数"],3/8)
            self.assertEqual(obj["历史读法合计（两种画法共用一次观测）"]["组数"],2)
            print(f"DENSE old hits {old['压笔组数']} omitted 0 pairs {old['组号重叠对数']}; "
                  f"new hits 0 omitted {new['因放不下未标']} pairs 0")
            no_page = label_audit.audit([dirs[0]],[])["投递统计"][0]
            self.assertEqual(no_page["新画法"]["状态"],"不可计算")
            self.assertEqual(no_page["本轮读法"]["状态"],"不可计算")
            self.assertEqual(before,{p:p.read_bytes() for p in data.rglob("*") if p.is_file()})

    def test_page_changed_but_read_and_ocr_still_match_the_round(self):
        groups = [dict(id="g1", ids=["gone"], n=1, bbox=[5,5,15,15], ocr="XY")]
        meta = dict(id="round", groups=groups, crop=dict(x0=0, y0=0, scale=1, w=80, h=60))
        page = dict(strokes=[], reads=[
            dict(req="round", anchor="g1", text="later", fix={"guess":"XY"}, t=5),
            dict(req="previous", anchor="g1", text="unrelated", t=1)])
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)/"data"/"submissions"/"round"
            d.mkdir(parents=True)
            (d/"meta.json").write_text(json.dumps(meta),"utf-8")
            Image.new("RGB",(80,60)).save(d/"crop.jpg")
            paper = Path(tmp)/"page.json"
            paper.write_text(json.dumps(page),"utf-8")
            result = label_audit.audit([d],[paper])["投递统计"][0]
            self.assertEqual(result["新画法"]["状态"], "不可计算")
            self.assertEqual(result["本轮读法"]["中位数"], 1)
            self.assertEqual(result["本轮读法"]["最低10条"][0]["电脑字数"], 2)
            import contextlib
            import io
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                label_audit.main([str(d), "--out-dir", str(d.parent.parent/"report")])
            self.assertFalse((d.parent.parent/"report").exists())
