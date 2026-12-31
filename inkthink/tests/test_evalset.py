"""tools/evalset.py 的测试：用临时目录造假数据，不碰真实数据。"""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import evalset  # noqa: E402

T = 1_700_000_000_000


def stroke(sid, t0, x, y, red=False, n=6):
    """一笔：从 (x, y) 往右下画一小段，像一个字的一笔。"""
    s = {"id": sid, "t0": t0, "w": 2.1, "pts": [[x + 4 * k, y + 3 * k, 0.5, 20 * k] for k in range(n)]}
    if red:
        s["c"] = "r"
    return s


def fake_data(tmp):
    """一页：红字一组（3 笔，回答过它）、黑字一组（3 笔）；两次投递；一份对话记录（一次当场回答、一次晚到的回答）。"""
    data, proj = Path(tmp) / "data", Path(tmp) / "projects"
    red = [stroke(f"r{k}", T + 100 * k, 100 + 30 * k, 100, red=True) for k in range(3)]
    black = [stroke(f"b{k}", T + 60000 + 100 * k, 100 + 30 * k, 400) for k in range(3)]
    page = {"v": 1, "strokes": red + black, "reads": [],
            "ai": [{"id": "w1", "type": "write", "q": "这步对吗", "on": ["r0", "r1", "r2"], "text": "对"}]}
    nb = data / "notebooks" / "scratch"
    nb.mkdir(parents=True)
    (nb / "page-0000.json").write_text(json.dumps(page), "utf-8")
    (nb / "meta.json").write_text("{}", "utf-8")
    subs = data / "submissions"
    old = {"id": "20261022-075103-1f73", "now": T + 90000,  # 旧投递：分组只有时间和颜色
           "groups": [{"id": "g1", "t0": T, "t1": T + 300, "n": 3, "red": True}]}
    new = {"id": "20261030-045223-0a53", "now": T + 90000,  # 新投递：带着每组的笔迹 id
           "groups": [{"id": "g2", "ids": ["b0", "b1", "b2"], "red": False}]}
    for m in (old, new):
        (subs / m["id"]).mkdir(parents=True)
        (subs / m["id"] / "meta.json").write_text(json.dumps(m), "utf-8")

    def line(obj):
        return json.dumps(obj, ensure_ascii=False)
    use1 = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u1", "name": "mcp__inkpad__ink_confirm",
            "input": {"submission": old["id"], "questions": [{"anchor": "g1", "guess": "这步对么", "question": "这是？"}]}}]}}
    res1 = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "u1",
            "content": "1. g1：这是？（你读成「这步对么」）→ 是「这步对吗」。\n（不必再把这些读法用 read 写回草稿纸，直接用于理解。）"}]}}
    use2 = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u2", "name": "mcp__inkpad__ink_confirm",
            "input": {"submission": new["id"], "questions": [{"anchor": "g2", "guess": "平均速度", "question": "这几个字？"}]}}]}}
    res2 = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "u2", "content": "用户还没回答，先往下做。"}]}}
    late = {"type": "user", "message": {"content": "【草稿纸·确认】你之前在草稿纸上问我拿不准的字迹（草稿本第 1 页），我现在回答了：\n"
            "1. g2：这几个字？（你读成「平均速度」）→ 对，是「平均速度」。\n请据此继续。"}}
    (proj / "p1").mkdir(parents=True)
    (proj / "p1" / "s.jsonl").write_text("\n".join(line(x) for x in (use1, res1, use2, res2, late)), "utf-8")
    return data, proj


def fake_reco(groups):
    return {gid: ["这步对吗" if i == 0 else "平均速渡"] for i, (gid, _) in enumerate(groups)}


S1, S2, S3, SB = "20261201-010000-aaaa", "20261201-020000-bbbb", "20261201-030000-cccc", "20261201-005000-dddd"


def sig(*ids):
    """读法、组上的 version：[[笔号, 颜色, 粗细, 点数, 校验], ...]（这里只用到笔号）。"""
    return [[i, "", 2.1, 6, 0] for i in ids]


def fake_subs(tmp):
    """指定交稿用的假数据：空白本子一页，三次交稿（S1、S2 要，S3 不要）；PDF 本子一页（和空白本子共用 A 组的笔），一次交稿 SB。
    A 组 a0–a2 黑：几次都在。B 组 b0–b2 黑：b2 在 S1 和 S2 之间擦掉，S1 认 {b0,b1,b2}、S2 认 {b0,b1}；b9 在 S2 之后才擦，S2 还算它在。
    C 组 r0–r2 红：用户确认过，另有一条更新的 AI 读法。D 组 d0–d2 黑：S1 之后才写，只有 Windows 识别。F 组只在 S3。
    一份对话记录给 A 一个确认的读法：指定交稿时不读它。"""
    data, proj = Path(tmp) / "data", Path(tmp) / "projects"
    a = [stroke(f"a{k}", T + 100 * k, 100 + 30 * k, 100) for k in range(3)]
    b = [stroke(f"b{k}", T + 1000 + 100 * k, 100 + 30 * k, 400) for k in range(3)] + [stroke("b9", T + 1400, 190, 400)]
    b[2]["erasedAt"], b[3]["erasedAt"] = T + 50000, T + 95000
    c = [stroke(f"r{k}", T + 2000 + 100 * k, 100 + 30 * k, 700, red=True) for k in range(3)]
    d = [stroke(f"d{k}", T + 60000 + 100 * k, 100 + 30 * k, 1000) for k in range(3)]
    f = [stroke(f"f{k}", T + 92000 + 100 * k, 100 + 30 * k, 1300) for k in range(3)]
    e = [dict(stroke(f"e{k}", T + 70000 + 100 * k, 100 + 30 * k, 1600), erasedAt=T + 80000) for k in range(2)]  # S2 之前整组擦光
    n = [stroke("n0", T + 85000, 215, 100)]  # S2 之前紧挨着 A 写的一笔（单独一组）：画 A 的图时当上下文
    reads = [
        {"req": S1, "t": T + 41000, "anchor": "g1", "ids": ["a0", "a1", "a2"], "version": sig("a0", "a1", "a2"), "text": "A 旧读法"},
        {"req": S2, "t": T + 91000, "anchor": "g1", "ids": ["a0", "a1", "a2"], "version": sig("a0", "a1", "a2"), "text": "A 新读法"},
        # 没有 version 的旧读法：认读它时还没擦的笔（b2 那时还在）
        {"req": S1, "t": T + 42000, "anchor": "g2", "ids": ["b0", "b1", "b2", "b9"], "text": "B 第一次"},
        # 用户更正过（旧样子，只有 fix.live）
        {"req": S2, "t": T + 91000, "anchor": "g2", "ids": ["b0", "b1", "b9"], "text": "B 改过的",
         "fix": {"id": "x1", "at": T + 93000, "guess": "B 猜的", "live": ["b0", "b1", "b9"]}, "pid": "P1"},
        {"req": S1, "t": T + 43000, "anchor": "g3", "ids": ["r0", "r1", "r2"], "text": "C 确认的", "cardId": "c1", "reviewOnly": True,
         "fix": {"id": "c1", "confirmed": True, "at": T + 44000, "version": sig("r0", "r1", "r2"), "live": ["r0", "r1", "r2"],
                 "guess": "C 确认的"}, "pid": "P2", "version": sig("r0", "r1", "r2")},
        {"req": S2, "t": T + 91500, "anchor": "g3", "ids": ["r0", "r1", "r2"], "version": sig("r0", "r1", "r2"), "text": "C AI 后来读的"},
        {"req": S2, "t": T + 91600, "anchor": "g4", "ids": ["d0", "d1", "d2"], "text": "D 作废", "apart": True},
        {"req": S2, "t": T + 91700, "anchor": "g4", "ids": ["d0", "d1", "d2"], "text": "D 没核成", "reviewOnly": True},
    ]
    pad = {"v": 1, "strokes": a + b + c + d + f + e + n, "reads": reads, "ai": []}
    book = {"v": 1, "strokes": [dict(s) for s in a], "reads": [], "ai": []}
    nbs = data / "notebooks"
    (nbs / "pad-p1").mkdir(parents=True)
    (nbs / "pad-p1" / "page-0000.json").write_text(json.dumps(pad, ensure_ascii=False), "utf-8")
    book_dir = nbs / ("book-" + hashlib.sha1("讲义.pdf".encode()).hexdigest()[:12])  # 照 server._nb_dir 的命名
    book_dir.mkdir()
    (book_dir / "page-0003.json").write_text(json.dumps(book, ensure_ascii=False), "utf-8")

    def grp(gid, ss, now, **kw):
        live = [s for s in ss if not (s.get("erasedAt") and s["erasedAt"] <= now)]
        return dict(id=gid, ids=[s["id"] for s in ss], n=len(ss), erased=len(ss) - len(live),
                    red=any(s.get("c") == "r" for s in ss), version=sig(*[s["id"] for s in live]), **kw)
    metas = {
        S1: {"nb": "pad:p1", "page_key": "p0000", "now": T + 40000,
             "groups": [grp("g1", a, T + 40000), grp("g2", b, T + 40000), grp("g3", c, T + 40000),
                        dict(id="g6", ids=["zz0", "zz1"], n=2, erased=0, red=False)]},  # 笔在页面文件里找不到
        S2: {"nb": "pad:p1", "page_key": "p0000", "now": T + 90000,
             "groups": [grp("g1", a, T + 90000), grp("g2", b, T + 90000), grp("g3", c, T + 90000),
                        grp("g4", d, T + 90000, reco=["D 的识别", "D 的第二"]), grp("g8", e, T + 90000),
                        grp("g9", n, T + 90000)]},
        S3: {"nb": "pad:p1", "page_key": "p0000", "now": T + 99000, "groups": [grp("g5", f, T + 99000)]},
        SB: {"nb": "book:讲义.pdf", "page_key": "p0003", "now": T + 30000, "groups": [grp("g7", a, T + 30000)]},
    }
    for sid, m in metas.items():
        (data / "submissions" / sid).mkdir(parents=True)
        (data / "submissions" / sid / "meta.json").write_text(json.dumps(dict(m, id=sid), ensure_ascii=False), "utf-8")
    use = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u1", "name": "mcp__inkpad__ink_confirm",
           "input": {"submission": S1, "questions": [{"anchor": "g1", "guess": "A 对话里的", "question": "？"}]}}]}}
    res = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "u1",
           "content": "1. g1：？（你读成「A 对话里的」）→ 对，是「A 对话里的」。"}]}}
    (proj / "p1").mkdir(parents=True)
    (proj / "p1" / "s.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in (use, res)), "utf-8")
    return data, proj


def no_reco(groups):
    raise AssertionError("给了 --no-reco 还在现跑 Windows 识别")


KA, KB1, KB2, KC, KD = "a0|a1|a2", "b0|b1|b2|b9", "b0|b1|b9", "r0|r1|r2", "d0|d1|d2"


class EvalsetTest(unittest.TestCase):
    def test_parse_confirm(self):
        inp = {"questions": [{"anchor": "g1", "guess": "ρ"}, {"anchor": "g2", "guess": "a"}, {"anchor": "g3", "guess": "b"}]}
        res = "1. g1：这是？（你读成「ρ」）→ 对，是「ρ」。\n2. g2：那个？（你读成「a」）→ 是「α」。\n3. g3：？ → 我没有回答（跳过了）"
        self.assertEqual(evalset.parse_confirm(inp, res), {"g1": "ρ", "g2": "α"})

    def test_build_picks_confirmed_and_keeps_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_data(tmp)
            out = data / "evalset"
            c = evalset.build(data, [str(proj)], n=5, reco=fake_reco)
            self.assertEqual((c["total"], c["confirm"]), (2, 2))          # 两组都有用户确认的读法（一次晚到）
            items = evalset.load_items(out)
            self.assertEqual(sorted(it["draft"] for it in items), ["平均速度", "这步对吗"])
            self.assertTrue(all(it["source"] == "confirm" for it in items))
            self.assertTrue((out / items[0]["img"]).is_file())
            self.assertGreater(items[0]["h"], 30)                          # 字放大了
            evalset.save_labels(out, {items[0]["key"]: {"truth": "x", "checked": True}})
            evalset.build(data, [str(proj)], n=5, reco=fake_reco)          # 再生成：核对过的答案还在
            self.assertEqual(evalset.load_labels(out)[items[0]["key"]]["truth"], "x")

    def test_score_cer(self):
        self.assertEqual(evalset.edit_distance("平均速渡", "平均速度"), 1)
        self.assertEqual(evalset.norm("Ｃ  = π d"), "C=πd")
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_data(tmp)
            evalset.build(data, [str(proj)], n=5, reco=fake_reco)
            out = data / "evalset"
            self.assertEqual(evalset.score(out)["n"], 0)                   # 没核对过：不算
            r = evalset.score(out, confirmed=True)
            self.assertEqual((r["n"], r["chars"]), (2, 8))
            self.assertLessEqual(r["edits"], 2)
            key = next(it["key"] for it in evalset.load_items(out) if it["draft"] == "平均速度")
            evalset.save_labels(out, {key: {"truth": "平均速度", "checked": True}})
            r = evalset.score(out)
            self.assertEqual((r["n"], r["edits"], r["cer"]), (1, 1, 0.25))

    def test_score_by_language_and_rerun(self):
        """分数按标准答案的语种分开列；reco 用现在的识别（先判断语种）重新认一遍。"""
        self.assertEqual([evalset.lang_of(t) for t in ("今天", "coffee", "买 coffee", "3.5")], ["中文", "英文", "中英混写", "符号"])
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_data(tmp)
            evalset.build(data, [str(proj)], n=5, reco=fake_reco)
            out = data / "evalset"
            r = evalset.score(out, confirmed=True)
            self.assertEqual((r["by"]["中文"]["n"], r["by"]["英文"]["n"], r["by"]["中英混写"]["n"]), (2, 0, 0))
            hyp, langs = evalset.run_reco(data, out, reco=lambda gs: {gid: {"text": ["平均速度"], "lang": "zh"} for gid, _ in gs})
            self.assertEqual((len(hyp), set(langs.values())), (2, {"zh"}))
            self.assertEqual(evalset.score(out, confirmed=True, hyp=hyp)["edits"], 4)  # 「这步对吗」全错 4 个字，另一组全对

    def test_image_shows_neighbours(self):
        """不指定交稿时，图的上下文是页面现在没擦的笔（2026-12-16 加）。"""
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_data(tmp)
            f = data / "notebooks" / "scratch" / "page-0000.json"
            page = json.loads(f.read_text("utf-8"))
            page["strokes"] += [stroke("x0", T + 200000, 215, 100), dict(stroke("x1", T + 201000, 215, 400), erasedAt=T + 202000)]
            f.write_text(json.dumps(page), "utf-8")
            evalset.build(data, [str(proj)], n=2, reco=fake_reco)
            items = {it["key"]: it for it in evalset.load_items(data / "evalset")}

            def colours(key):
                return {c for _, c in Image.open(data / "evalset" / items[key]["img"]).convert("RGB").getcolors(1 << 20)}
            self.assertTrue({evalset.FAINT[""], evalset.BOX} <= colours("r0|r1|r2"))  # 紧挨着的 x0 画淡、框出这组
            self.assertFalse({evalset.FAINT[""], evalset.BOX} & colours("b0|b1|b2"))  # 旁边那笔 x1 擦掉了：不画

    def test_serve_saves_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_data(tmp)
            evalset.build(data, [str(proj)], n=5, reco=fake_reco)
            out = data / "evalset"
            srv = evalset.serve(out, 0)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            try:
                page = urllib.request.urlopen(base + "/").read().decode("utf-8")
                self.assertIn("手写评测集核对", page)
                d = json.loads(urllib.request.urlopen(base + "/data").read())
                key = d["items"][0]["key"]
                body = json.dumps({key: {"truth": "改过的", "checked": True}, "别的": {"truth": "x"}}).encode()
                req = urllib.request.Request(base + "/save", body, {"Content-Type": "application/json"})
                self.assertEqual(urllib.request.urlopen(req).status, 200)
                self.assertEqual(evalset.load_labels(out), {key: {"truth": "改过的", "checked": True}})  # 不认识的不存
                img = urllib.request.urlopen(base + "/" + d["items"][0]["img"]).read()
                self.assertTrue(img.startswith(b"\x89PNG"))
            finally:
                srv.shutdown()
                srv.server_close()


class SubsTest(unittest.TestCase):
    """--subs、--pick、--no-reco、--out（2026-12-16 加）。"""

    def build(self, data, proj, out, **kw):
        # 指定交稿时不读对话记录：一读就报错
        with mock.patch.object(evalset, "transcripts", side_effect=AssertionError("指定交稿时读了对话记录")):
            return evalset.build(data, [str(proj)], out=out, **kw)

    def test_subs_identity_by_strokes_alive_at_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_subs(tmp)
            out = Path(tmp) / "gt"
            c = self.build(data, proj, out, subs=[S1, S2, SB], reco=fake_reco)
            items = {it["key"]: it for it in evalset.load_items(out)}
            self.assertEqual(set(items), {KA, KB1, KB2, KC, KD})          # F 只在没给的 S3；找不到笔的、整组擦光的不要
            self.assertEqual(items[KA]["subs"], {SB: "g7", S1: "g1", S2: "g1"})  # 几次（连 PDF 页那次）笔集合一样：一条
            self.assertEqual(items[KB1]["subs"], {S1: "g2"})               # b2 在 S1 之后才擦：S1 还算它在
            self.assertEqual(items[KB2]["subs"], {S2: "g2"})               # b9 在 S2 之后才擦：S2 还算它在
            self.assertEqual(items[KD]["subs"], {S2: "g4"})
            self.assertEqual(c["subs"], {S1: 3, S2: 4, SB: 1})
            self.assertFalse((data / "evalset").exists())                  # 输出在 out，不在 <data>/evalset
            _, infos = evalset.from_subs(data, [S1, S2])
            self.assertEqual((infos[S1]["lost"], infos[S1]["kept"], infos[S2]["erased"], infos[S2]["kept"]), (1, 3, 1, 5))
            self.assertEqual(sum(i["erased_mismatch"] + i["version_mismatch"] for i in infos.values()), 0)
            with self.assertRaises(ValueError):
                evalset.from_subs(data, ["20991231-000000-none"])

    def test_subs_prefill_from_page_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_subs(tmp)
            out = Path(tmp) / "gt"
            self.build(data, proj, out, subs=[S1, S2, SB], reco=fake_reco)
            got = {it["key"]: (it["draft"], it["source"]) for it in evalset.load_items(out)}
            self.assertEqual(got[KA], ("A 新读法", "read"))                # 最新的 AI 读法；对话记录里的确认不用
            self.assertEqual(got[KB1], ("B 第一次", "read"))               # 没有 version：认读它时还没擦的笔
            self.assertEqual(got[KB2], ("B 改过的", "fix"))                # 用户更正的（只有 fix.live）
            self.assertEqual(got[KC], ("C 确认的", "confirm"))             # 用户确认的排在更新的 AI 读法前面
            self.assertEqual(got[KD], ("D 的识别", "reco"))                # 作废的、没核成的读法不要；用交稿里存着的识别
            self.assertEqual(evalset.score(out, confirmed=True)["n"], 2)   # 用户核过的两条（已确认、已更正）直接当答案

    def test_pick_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_subs(tmp)
            out, f = Path(tmp) / "gt", Path(tmp) / "pick.json"
            f.write_text(json.dumps([["a2", "a0", "a1"], "r0|r1|r2", {"ids": ["d0", "d1", "d2"], "why": "公式"},
                                     {"key": "b0|b1|b9"}, ["a0", "a1", "a2"]]), "utf-8")
            keys = evalset.read_pick(f)
            self.assertEqual(keys, [KA, KC, KD, KB2])                       # 照文件的顺序，重复的只留一次
            self.build(data, proj, out, subs=[S1, S2, SB], keys=keys, reco=fake_reco)
            items = evalset.load_items(out)
            self.assertEqual([(it["id"], it["key"]) for it in items], [("e01", KA), ("e02", KC), ("e03", KD), ("e04", KB2)])
            self.assertEqual(sorted(p.name for p in (out / "img").glob("*.png")), ["e01.png", "e02.png", "e03.png", "e04.png"])
            with self.assertRaises(ValueError):                             # 找不到的那条：报错，不悄悄少一条
                self.build(data, proj, out, subs=[S1, S2], keys=[KA, "zz0|zz1"], reco=fake_reco)
            f.write_text(json.dumps({"keys": [KA]}), "utf-8")
            with self.assertRaises(ValueError):
                evalset.read_pick(f)
            # 不指定交稿时也能用：从所有页的组里按笔号挑
            data2, proj2 = fake_data(Path(tmp) / "plain")
            evalset.build(data2, [str(proj2)], keys=["b0|b1|b2"], reco=fake_reco)
            self.assertEqual([it["key"] for it in evalset.load_items(data2 / "evalset")], ["b0|b1|b2"])

    def test_no_reco(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_subs(tmp)
            out = Path(tmp) / "gt"
            self.build(data, proj, out, subs=[S2], reco=no_reco, live_reco=False)   # 一现跑识别就报错
            items = {it["key"]: it for it in evalset.load_items(out)}
            self.assertEqual(items[KD]["reco"], ["D 的识别", "D 的第二"])     # 用交稿里存着的
            self.assertEqual(items[KA]["reco"], [])
            self.build(data, proj, out, subs=[S2], reco=lambda gs: {gid: ["现认的"] for gid, _ in gs})
            items = {it["key"]: it for it in evalset.load_items(out)}
            self.assertEqual((items[KD]["reco"], items[KD]["draft"]), (["现认的"], "D 的识别"))  # 不给 --no-reco：照旧现跑

    def test_cli_out_subs_pick_no_reco_keeps_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, proj = fake_subs(tmp)
            out, f = Path(tmp) / "gt", Path(tmp) / "pick.json"
            f.write_text(json.dumps([KC.split("|"), KA.split("|")]), "utf-8")
            args = ["build", "--data", str(data), "--projects", str(proj), "--subs", S1, S2, SB, "--pick", str(f),
                    "--no-reco", "--out", str(out)]
            buf = io.StringIO()
            with mock.patch.object(evalset, "transcripts", side_effect=AssertionError("读了对话记录")), \
                    mock.patch.object(evalset.recognize, "recognize", side_effect=AssertionError("现跑了识别")), \
                    contextlib.redirect_stdout(buf):
                self.assertEqual(evalset.main(args), 0)
                items = evalset.load_items(out)
                self.assertEqual([(it["id"], it["key"], it["subs"]) for it in items],
                                 [("e01", KC, {S1: "g3", S2: "g3"}), ("e02", KA, {SB: "g7", S1: "g1", S2: "g1"})])
                labels = {KA: {"truth": "核过的", "checked": True}, "以前的": {"truth": "x", "checked": True}}
                evalset.save_labels(out, labels)
                self.assertEqual(evalset.main(args), 0)                    # 再生成：核过的答案不动
                self.assertEqual(evalset.load_labels(out), labels)
                self.assertEqual(evalset.main(["score", "--data", str(data), "--out", str(out)]), 0)
            self.assertIn("CER：1.0（1 组", buf.getvalue())                 # score 读的是 out 里的答案（核过的那条，没有识别）
            self.assertFalse((data / "evalset").exists())


DRAFTS = ("A 新读法", "B 第一次", "B 改过的", "C 确认的", "D 的识别", "D 的第二")


class BlindTest(unittest.TestCase):
    """出题的 AI 不能又当答题的（2026-12-16）：网页不显示读法、--blank、图带上下文、「我自己也认不出」。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data, self.proj = fake_subs(self.tmp.name)
        self.out = Path(self.tmp.name) / "gt"

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, **kw):
        with mock.patch.object(evalset, "transcripts", side_effect=AssertionError("指定交稿时读了对话记录")):
            return evalset.build(self.data, [str(self.proj)], out=self.out, subs=[S1, S2, SB], **kw)

    @contextlib.contextmanager
    def served(self):
        srv = evalset.serve(self.out, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{srv.server_address[1]}"
        finally:
            srv.shutdown()
            srv.server_close()

    def save(self, base, labels):
        req = urllib.request.Request(base + "/save", json.dumps(labels).encode(), {"Content-Type": "application/json"})
        self.assertEqual(urllib.request.urlopen(req).status, 200)

    def test_page_shows_no_readings(self):
        self.build(reco=fake_reco)                                          # 不加 --blank：items.json 里还有读法
        self.assertTrue(any(it["draft"] for it in evalset.load_items(self.out)))
        with self.served() as base:
            self.save(base, {KA: {"truth": "用户自己打的", "checked": True}})
            page = urllib.request.urlopen(base + "/").read().decode("utf-8")
            raw = urllib.request.urlopen(base + "/data").read().decode("utf-8")
        d = json.loads(raw)
        self.assertEqual(len(d["items"]), 5)
        for it in d["items"]:                                               # 只给画图要的几项
            self.assertEqual(set(it), set(evalset.PAGE_FIELDS))
        for text in DRAFTS + ("这步对吗", "平均速渡", "预填", "Windows 识别", "来源"):
            self.assertNotIn(text, page)
            self.assertNotIn(text, raw)
        for name in ("draft", "reco", "source", "%SRC%"):                  # 网页脚本里也不碰读法
            self.assertNotIn(name, page)
        self.assertEqual(d["labels"][KA]["truth"], "用户自己打的")          # 用户自己以前打的照样带回去
        self.assertEqual(page.count("<button"), 1)                          # 只加了「我自己也认不出」一个按钮
        self.assertIn("我自己也认不出", page)
        self.assertEqual(page.count('type="text"'), 1)                      # 一个输入框

    def test_blank(self):
        c = self.build(reco=no_reco, blank=True)                            # --blank：连识别也不现跑
        self.assertEqual((c["total"], c["none"], c["with_reco"]), (5, 5, 0))
        items = evalset.load_items(self.out)
        self.assertEqual({(it["draft"], it["source"], tuple(it["reco"]), it["formula"]) for it in items}, {("", "", (), False)})
        self.assertEqual(evalset.score(self.out, confirmed=True)["n"], 0)  # 没有预填，「已确认」也不能直接当答案
        raw = (self.out / "items.json").read_text("utf-8")
        for text in DRAFTS:
            self.assertNotIn(text, raw)
        args = ["build", "--data", str(self.data), "--projects", str(self.proj), "--subs", S1, S2, SB, "--out", str(self.out)]
        buf = io.StringIO()
        with mock.patch.object(evalset, "transcripts", side_effect=AssertionError("读了对话记录")), \
                mock.patch.object(evalset.recognize, "recognize", side_effect=AssertionError("现跑了识别")), \
                contextlib.redirect_stdout(buf):
            self.assertEqual(evalset.main(args + ["--blank"]), 0)
        self.assertIn("没有读法 5", buf.getvalue())
        self.assertFalse(any(it["draft"] or it["reco"] for it in evalset.load_items(self.out)))

    def test_image_shows_neighbours(self):
        from PIL import Image
        self.build(reco=no_reco, live_reco=False, keys=[KA, KD])
        items = {it["key"]: it for it in evalset.load_items(self.out)}

        def colours(key):
            im = Image.open(self.out / items[key]["img"]).convert("RGB")
            return {c for _, c in im.getcolors(1 << 20)}
        a, d = colours(KA), colours(KD)
        self.assertIn(evalset.INK[""], a)                                   # 这一组照原色
        self.assertIn(evalset.FAINT[""], a)                                 # 紧挨着的 n0 画淡
        self.assertIn(evalset.BOX, a)                                       # 框出是哪一组
        self.assertIn(evalset.INK[""], d)
        self.assertNotIn(evalset.FAINT[""], d)                              # 300 像素外的 C 不画
        self.assertNotIn(evalset.BOX, d)                                    # 旁边没有别的笔：不画框
        self.assertGreater(items[KA]["w"], items[KD]["w"])                  # A 的图带上了右边那一笔

    def test_unreadable(self):
        self.build(reco=no_reco, live_reco=False)
        ids = {it["key"]: it["id"] for it in evalset.load_items(self.out)}
        with self.served() as base:
            self.save(base, {KA: {"truth": "随便", "checked": True, "unreadable": True},  # 两个都给：认不出为准
                             KD: {"truth": "D 对的", "checked": True},
                             KC: {"truth": "", "checked": False, "unreadable": True}})
        self.assertEqual(evalset.load_labels(self.out), {
            KA: {"truth": "随便", "checked": False, "unreadable": True},
            KD: {"truth": "D 对的", "checked": True},
            KC: {"truth": "", "checked": False, "unreadable": True}})
        self.assertEqual(evalset.truths(self.out), {ids[KD]: "D 对的"})
        self.assertEqual(evalset.truths(self.out, confirmed=True), {ids[KD]: "D 对的", ids[KB2]: "B 改过的"})  # C 已确认，但用户这回认不出
        r = evalset.score(self.out)
        self.assertEqual((r["n"], r["unreadable"]), (1, 2))
        self.assertEqual((evalset.score(self.out, confirmed=True)["n"]), 2)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            evalset.main(["score", "--data", str(self.data), "--out", str(self.out)])
            evalset.print_score("别的读法", evalset.score(self.out, hyp={}))
        self.assertEqual(buf.getvalue().count("用户认不出、不算的 2 组"), 2)


if __name__ == "__main__":
    unittest.main()
