"""替已接入的对话取页。后台只送短话，认领和确认由钩子完成。"""
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from . import common, panel

CLAIM_WAIT_S = 90
BUSY_STALE_S = 600
BUSY_GRACE_S = 3
RETRY_WINDOW_S = 600
RELOAD = 75


TRIGGER = ("【草稿纸】平板上交来了新的一页（submission={sub}）。这一页的说明和要看的图由系统消息给出："
           "先用 read_file 看里面列的图，再用 ink_reply（submission 填 {sub}）把回答和读法写回纸上，"
           "对话里只用半句话说写了什么。如果没有看到那条系统消息，这一页已经处理过或被用户收回了："
           "什么都不用做，直接结束这一轮。")


def build_trigger_prompt(sub, lang=None):
    """叫对话来取页的那句话（英文在 common.EN["TRIGGER"]）。lang：没给按桥存着的 aiLang（common.ai_lang）。"""
    return common.say("TRIGGER", TRIGGER, lang).format(sub=sub)


def source_times():
    times = {p.name: p.stat().st_mtime_ns for p in Path(__file__).parent.glob("*.py")}
    settings = os.environ.get("INKPAD_AGY_SETTINGS", "").strip()
    if settings:
        try:
            times["__settings__"] = Path(settings).stat().st_mtime_ns
        except OSError:
            pass
    return times


def is_busy(record, sent, now, run_state=""):
    if sent and now - sent["at"] < CLAIM_WAIT_S:
        return True
    if run_state in ("RUN_STATE_RUNNING", "RUN_STATE_CANCELLING"):
        return True
    busy_age = now - record.get("busy_at", record.get("updated_at", 0))
    if run_state == "RUN_STATE_IDLE":
        return bool(record.get("busy") and busy_age < BUSY_GRACE_S)
    return bool(record.get("busy") and busy_age < BUSY_STALE_S)


clock = time.monotonic  # 量服务等了多久；测试里换成假的


class Sidecar:
    def __init__(self, reloading=False):
        self.pid = str(os.getpid())
        self.pid_file = common.state_dir() / "bridge.pid"
        self.sources = source_times()
        self.queues = {}
        self.last_prune = time.time()
        self.offline = False
        self.sleep_s = 1.5
        self.panel = None
        if not reloading:
            common.atomic_text(self.pid_file, self.pid)
            for sess in common.list_sessions():
                if not sess.get("ink") and not sess.get("sleeping") and self.last_prune - sess.get("updated_at", 0) > 7 * 86400:
                    common.forget_session(sess["sid"])  # 断开了、删掉了的对话留下的旧记录
                elif sess.get("busy"):
                    common.update_session(sess["sid"], {"busy": False})
            for path in (common.state_dir() / "inbox").glob("*.txt"):
                if self.last_prune - path.stat().st_mtime > 7 * 86400:
                    path.unlink(missing_ok=True)
        found = bool(common.find_agentapi())
        common.append_log("bridge.log", "桥已启动，" + ("找到 agentapi。" if found else "找不到 agentapi。"))
        self.panel = panel.maybe_start_panel(self)  # 放在最后：前面出错时不留下一个没人停的面板

    def prune(self, sess, now):
        sid = sess["sid"]
        hours = float(os.environ.get("INKPAD_AGY_IDLE_EXPIRE_HOURS", "72"))
        last = sess.get("last_active_at", sess["updated_at"])
        expired = hours > 0 and now - last > hours * 3600
        archived = False
        if expired:
            exists, info = None, {}
        else:
            ls_exists, ls_info = common.get_conversation_state(sid, timeout=2.0)
            if ls_exists is False:
                exists, info = False, {}
            elif ls_exists is True and ls_info.get("archived"):
                exists, info, archived = True, {}, True
            elif ls_exists is True and sess.get("cwd"):
                exists, info = True, {}
            else:
                exists, info = common.fetch_conversation_metadata(sid, timeout=6)
        if expired or archived or exists is False:
            def pause(record):
                if record.get("last_active_at") != sess.get("last_active_at"):
                    return False
                record.update(ink=False, sleeping=(expired or archived), deleted=exists is False)
            if not common.update_session(sid, pause).get("ink"):
                common.http_json("POST", "/bridge/bye", {"sid": sid}, timeout=4)
        elif info.get("cwd") and not sess.get("cwd"):
            common.update_session(sid, info)

    def send(self, sid, sub, body, now):
        """锁内复查忙闲并占位。执行平台命令时释放锁，让同时启动的钩子能认领。"""
        path = common.sent_path(sid)
        status = "skip"
        ticket = {}
        ls_exists, ls_info = common.get_conversation_state(sid, timeout=2.0)
        run_state = ls_info.get("run_state", "") if ls_exists is True else ""

        def reserve(record):
            nonlocal status, ticket
            sent = common.read_json(path)
            if not record.get("ink") or (sent.get("sub") == sub and now - sent["at"] < CLAIM_WAIT_S):
                return False
            if is_busy(record, sent, now, run_state=run_state):
                status = "queued"
                return False
            if run_state == "RUN_STATE_IDLE" and record.get("busy"):
                record["busy"] = False
            attempts = {k: v for k, v in record.get("attempts", {}).items() if now - v[0] < RETRY_WINDOW_S}
            start, count = attempts.get(sub, [now, 0])
            if count >= 2:
                return False
            common.atomic_text(common.inbox_path(sub), common.adapt_text(body))
            ticket = {"sub": sub, "at": now, "attempt": count + 1}
            attempts[sub] = [start, count + 1]
            record.update(attempts=attempts, last_active_at=now)
            common.atomic_write_json(path, ticket)
            status = "sent"

        common.update_session(sid, reserve)
        if status != "sent":
            return status
        fail_reason = ""
        try:
            # 叫醒的话和这一页的消息用同一种语言（按消息开头的标记认，见 common.text_lang）
            result = common.run_agentapi(["send-message", "--title=ThinkPaper", sid,
                                          build_trigger_prompt(sub, common.text_lang(body))], 60)
            success = result.returncode == 0
            if not success:
                fail_reason = f"退出码 {result.returncode}"
        except (OSError, subprocess.TimeoutExpired) as exc:
            success = False
            fail_reason = type(exc).__name__
        if not success:
            common.append_log("bridge.log", f"送达失败（{fail_reason}）。")
            with common.locked(common.session_path(sid)):
                if common.read_json(path) == ticket:
                    path.unlink(missing_ok=True)
            common.progress(sid, sub, "unreachable")
        return status

    def poll(self, sessions, now=None, wait=0):
        sids = ",".join(quote(sess["sid"], safe="") for sess in sessions)
        query = urlencode({"sids": sids, "ack": 1, "wait": f"{wait:g}"}, safe=",")
        url = "/bridge/poll?" + query
        common.atomic_write_json(common.state_dir() / "bridge.alive", time.time() if now is None else now)
        ok, data = common.http_json("GET", url, timeout=wait + 6)
        if not ok:
            if not self.offline:
                common.append_log("bridge.log", "草稿纸服务离线。")
            self.offline = True
            return False
        if self.offline:
            common.append_log("bridge.log", "草稿纸服务已恢复。")
            self.offline = False
        owner = data.get("sid")
        unknown = data.get("unknown") or []
        if unknown is True:  # 服务还是不认 sids 的旧版（上线时桥先换成新代码、服务还没重启的那一会儿）：都重新登记
            unknown = [sess["sid"] for sess in sessions]
        unknown = set(unknown)
        withdrawn = data.get("withdrawn", {})
        for sess in sessions:
            sid = sess["sid"]
            if removed := withdrawn.get(sid):
                queue = self.queues.get(sid, {})
                for sub in removed:
                    queue.pop(sub, None)
                # 钩子也拿这把锁认领票。已经认领的那一轮继续由它向服务确认。
                path = common.sent_path(sid)
                with common.locked(common.session_path(sid)):
                    if common.read_json(path).get("sub") in removed:
                        path.unlink(missing_ok=True)
        # 先送刚领到的页，免得别的对话慢，把这一页等确认的时间耗掉。
        for sess in sorted(sessions, key=lambda s: s["sid"] != owner):
            sid = sess["sid"]
            if sid in unknown:
                current = common.load_session(sid)
                if current.get("ink"):  # 等页期间用户可能已经断开了这个对话
                    common.hello_session(current)
                continue
            item = data.get("submission") if sid == owner else None
            if item and item["id"] in withdrawn.get(sid, ()):
                item = None
            self.deliver(sess, item, now)
        return bool(data.get("submission"))

    def deliver(self, sess, item, now):
        sid = sess["sid"]
        sent = common.read_json(common.sent_path(sid))
        checked_at = time.time() if now is None else now
        if sent and checked_at - sent["at"] >= CLAIM_WAIT_S and sess.get("reported_expiry") != sent:
            ok, _ = common.progress(sid, sent["sub"], "unreachable")
            if ok:
                common.update_session(sid, {"reported_expiry": sent})
        send_at = time.time() if now is None else now
        queue = self.queues.setdefault(sid, {})
        fresh = None
        if item:
            sub = item["id"]
            if sub in common.load_delivered():
                common.ack(sid, sub)
                queue.pop(sub, None)
            elif sub not in queue and not (sub == sent.get("sub") and send_at - sent["at"] < CLAIM_WAIT_S):
                fresh = sub
                queue[sub] = item["text"]
        if not queue:
            return
        first = next(iter(queue))
        if first in common.load_delivered():
            common.ack(sid, first)
            status = "skip"
        else:
            status = self.send(sid, first, queue[first], send_at)
        if status != "queued":
            del queue[first]
        if fresh in queue:
            common.progress(sid, fresh, "queued")

    def tick(self, now=None, wait=0.0):
        started = time.time() if now is None else now
        if not self.pid_file.exists():
            common.atomic_text(self.pid_file, self.pid)
        elif self.pid_file.read_text("utf-8").strip() != self.pid:
            return 0
        if source_times() != self.sources:
            common.atomic_write_json(common.state_dir() / "bridge.alive", started)
            return RELOAD
        sessions = [s for s in common.list_sessions() if s.get("ink")]
        if started - self.last_prune >= 600:
            self.last_prune = started
            for sess in sessions:
                self.prune(sess, started)
            sessions = [s for s in common.list_sessions() if s.get("ink")]
        active = {s["sid"] for s in sessions}
        for sid in self.queues.keys() - active:
            del self.queues[sid]
        self.sleep_s = 1.5
        if sessions:
            if self.offline or any(self.queues.values()):
                wait = 0
            began = clock()
            got = self.poll(sessions, now, wait)
            waited = clock() - began
            # 领到了页、或者服务确实等了一阵才回话：马上再问。别的情况照老规矩隔 1.5 秒，免得空转——
            # 队列里有排着的页（对话在忙）、有对话要重新登记（服务没等就回话）、服务是不认 wait 的旧版。
            if not self.offline and wait > 0 and (got or waited >= wait / 2):
                self.sleep_s = 0.05
        else:
            common.atomic_write_json(common.state_dir() / "bridge.alive", started)
        return None

    def run(self):
        try:
            while True:
                try:
                    result = self.tick(wait=common.POLL_WAIT_S)
                    if result is not None:
                        return result
                except Exception as exc:
                    common.append_log("bridge.log", f"轮询失败：{type(exc).__name__}")
                time.sleep(self.sleep_s)
        finally:
            if self.panel is not None:
                self.panel.stop()


if __name__ == "__main__":
    raise SystemExit(Sidecar(reloading=globals().get("_RELOADING", False)).run())
