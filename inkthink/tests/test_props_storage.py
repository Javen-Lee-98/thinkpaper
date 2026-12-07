from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import backup
import layout
import server
import versions
from tests.proptools import integers, property_test, towards


def reordered(rng):
    n = rng.randint(3, 12)
    order = list(range(n))
    rng.shuffle(order)
    if order == sorted(order):
        order.reverse()
    return order, rng.randrange(n), rng.randrange(n)


class Storage(unittest.TestCase):
    @property_test(51000, reordered)
    def test_update_keeps_user_order_and_blanks(self, order, removed, after):
        """更新原文件后，保留页沿用用户排的先后，插入的纸跟最近仍在的前页。072af6f。打乱页序，随机删一页，在一处夹白纸。"""
        with TemporaryDirectory() as tmp:
            book = layout.Layout(Path(tmp)/"page-order.json", "book", len(order))
            book.pages = [book.pages[i] for i in order]
            blank = {"key": "b1234abcd"}
            book.pages.insert(after+1, blank)
            mapping = [i for i in range(len(order)) if i != removed]
            book.remap_pdf(mapping, len(mapping))
            got = [mapping[e["pdf"]] if "pdf" in e else e["key"] for e in book.pages]
            want = list(order)
            want.insert(after+1, blank["key"])
            want.remove(removed)
            self.assertEqual(got, want)

    @property_test(52000, integers((1, 38), (2, 14), (0, 1)))
    def test_busy_page_order(self, busy, count, write):
        """页序一时被占，解锁后新页序能写入并完整读回。47996ca。随机模拟前几次打开或替换遇锁，变本子页数。"""
        with TemporaryDirectory() as tmp:
            f = Path(tmp)/"order.json"
            book = layout.Layout(f, "book", count)
            book.pages.reverse()
            if write:
                real = layout.os.replace
                calls = 0

                def replace(src, dst):
                    nonlocal calls
                    calls += 1
                    if calls <= busy:
                        raise PermissionError("busy")
                    return real(src, dst)
                with patch.object(layout.os, "replace", replace), patch("time.sleep"):
                    book.save()
            else:
                book.save()
                real = f.read_text
                with patch.object(Path, "read_text", side_effect=[PermissionError("busy")]*busy + [real("utf-8")]), patch("time.sleep"):
                    self.assertEqual(layout.Layout(f, "book", count).pages, book.pages)
            self.assertEqual(layout.Layout(f, "book", count).pages, book.pages)

    @property_test(53000, integers((1, 2000), (1, 90), (0, 1)))
    def test_atomic_failure_leaves_only_original(self, n, length, during_write):
        """写到一半或替换失败时，原内容完整，目录只剩原文件。5005665。变两份文本的长度及出错时机。"""
        with TemporaryDirectory() as tmp:
            f = Path(tmp)/"record.json"
            original = "旧" * length
            f.write_text(original, encoding="utf-8")
            write = Path.write_text

            def partial(path, data, encoding):
                write(path, data[:n//2], encoding)
                raise OSError("partial write")

            fault = patch.object(Path, "write_text", partial) if during_write else patch.object(server.os, "replace", side_effect=OSError("replace"))
            with fault, self.assertRaises(OSError):
                server.write_whole(f, "新"*n)
            self.assertEqual(f.read_text("utf-8"), original)
            self.assertEqual(list(Path(tmp).iterdir()), [f])

    @property_test(54000, integers((1, 4), (0, 255), (0, 90), (0, 1)))
    def test_daily_keeps_generated_assets(self, n, byte, offset, nested):
        """每日备份带上插图和冲突副本，逐字节可取回。3150d89，计划第 109 行。变附件数量、内容、目录深度。"""
        with TemporaryDirectory() as tmp:
            root = Path(tmp)/"synthetic"
            want = {}
            for folder, suffix in (("figures", "png"), ("conflicts", "json")):
                parent = root/folder
                if nested:
                    parent /= "nested"
                parent.mkdir(parents=True)
                for i in range(n):
                    path = parent/f"sample-{offset+i}.{suffix}"
                    payload = bytes([byte, i]) if suffix == "png" else json.dumps([byte, i]).encode()
                    path.write_bytes(payload)
                    want["data/"+path.relative_to(root).as_posix()] = payload
            archive = backup.daily(root, Path(tmp)/"catalog", now=datetime(2026, 1, 4))
            with ZipFile(archive) as z:
                self.assertEqual({k: z.read(k) for k in z.namelist() if k.startswith("data/")}, want)

    @property_test(55000, integers((-100, 100), (-100, 100), (1, 80), (1, 80), (0, 6)))
    def test_write_place_requires_valid_box(self, x, y, w, h, variant):
        """回写给出的框只在四角有界、有限、面积为正时保留。5005665。生成合法框，再变一个坐标或交换边。"""
        box = [x, y, x+w, y+h]
        if variant:
            box[2] = (x, x-w, float("nan"), float("inf"), 20001+w, True)[variant-1]
        item = server.clean_item(dict(type="write", text="答", place=box))
        self.assertEqual(item.get("place"), None if variant else box)

    @unittest.expectedFailure
    @property_test(56000, integers((2, 10), (1, 90)), shrink=towards(2, 1))
    def test_original_reorder_preserves_page_identity(self, n, shift):
        """原稿里同一页挪了位置，墨迹仍能找到那页。待定表 C 178。生成文字全不同的页，循环挪动若干页。修好时去掉 expectedFailure。"""
        # 两页交换就是最小反例，seed=56000。给 align 真正的页文字接口，不读 PDF 文件。
        class TextPage:
            def __init__(self, text):
                self.text = text

            def get_text(self, mode):
                return self.text

        old = [TextPage(chr(0x4e00+i)*18) for i in range(n)]
        cut = 1+(shift-1) % (n-1)
        order = list(range(cut, n)) + list(range(cut))
        self.assertEqual(versions.align(old, [old[i] for i in order]), order)

    @unittest.expectedFailure
    @property_test(57000, integers((2, 8), (0, 50)), shrink=towards(2, 0))
    def test_undo_update_restores_user_order(self, n, which):
        """撤回一次删页的原稿更新，被删过的页也回到用户排的位置。待定表 C 178。把原文件页倒排，更新时删一页，再用反向对照撤回。修好时去掉 expectedFailure。"""
        # seed=57000；原稿两页倒排，更新删一页，再恢复原稿。
        with TemporaryDirectory() as tmp:
            book = layout.Layout(Path(tmp)/"order.json", "book", n)
            book.pages.reverse()
            before = [e["pdf"] for e in book.pages]
            gone = which % n
            kept = [i for i in range(n) if i != gone]
            book.remap_pdf(kept, len(kept))
            inverse = [None if i == gone else kept.index(i) for i in range(n)]
            book.remap_pdf(inverse, n)
            self.assertEqual([e["pdf"] for e in book.pages], before)
