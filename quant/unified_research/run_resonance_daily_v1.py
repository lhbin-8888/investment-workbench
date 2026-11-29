# -*- coding: utf-8 -*-
"""
共振优选 · 每日 13:35 自动刷新包装脚本 v1
=====================================================================
设计目的：把 resonance_picker_v2.py 的「选股落盘」升级为完整链路：
  ① 交易日校验（东财上证指数日K最新日期 == 今天），非交易日直接跳过，
     避免周末/节假日用过期 RDGP + 零资金流跑出垃圾结果并覆盖板块；
  ② 调用 resonance_picker_v2.py 落盘（源码 data/resonance-picks.json + 通达信 GXYX.blk）；
  ③ 0 命中兜底：v2 脚本空仓时不写板块，本脚本补一次清空，防止残留过期票；
  ④ 同步平台数据：源码 JSON → D:\\投研工作台\\data\\resonance-picks.json；
  ⑤ git 逐文件 add（禁止 add -A）→ 仅数据变化时 commit → 推送 Gitee 双分支 + GitHub；
     push 幂等执行（无新提交时秒回 up-to-date，顺带补偿上次失败）；
  ⑥ 全程写 logs/resonance_YYYYMMDD.log，pythonw.exe 静默运行也可排查。

用法：
  python run_resonance_daily_v1.py            # 正式全执行
  python run_resonance_daily_v1.py --dry-run  # 预演：只校验+跑选股，不写盘不推送
注册计划任务：setup_resonance_task_v1.ps1（每天 13:35）
"""
import os
import sys
import json
import time
import shutil
import subprocess
import argparse
import datetime
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = r"D:\投研工作台"
PICKER = os.path.join(BASE, "resonance_picker_v2.py")
SRC_JSON = os.path.join(BASE, "data", "resonance-picks.json")
PLATFORM_JSON = os.path.join(ROOT, "data", "resonance-picks.json")
BLOCK = r"D:\TDX\T0002\blocknew\GXYX.blk"
BACKUP_DIR = os.path.join(BASE, "blk_backup")
LOG_DIR = os.path.join(BASE, "logs")

GIT = r"C:\Program Files\Git\cmd\git.exe"
SSH = r"C:\Users\73873\.workbuddy\binaries\PortableGit\versions\1.3.0\usr\bin\ssh.exe"
REL_SRC = "quant/unified_research/data/resonance-picks.json"
REL_PLAT = "data/resonance-picks.json"

# 计划任务环境下显式锁定 HOME，确保 git/ssh 能找到 C:\Users\73873\.ssh 密钥
os.environ["HOME"] = r"C:\Users\73873"
os.environ["USERPROFILE"] = r"C:\Users\73873"

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
      "Referer": "https://quote.eastmoney.com/"}
KLINE_URL = ("https://push2his.eastmoney.com/api/qt/stock/kline/get"
             "?secid=1.000001&klt=101&fqt=0&lmt=3&end=20500101"
             "&fields1=f1&fields2=f51&ut=fa5fd1943c7b386f172d6893dbfba10b")

_LOGFILE = None


def log(msg):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg)
    try:
        print(line)
    except Exception:
        pass  # pythonw.exe 无控制台，忽略
    if _LOGFILE:
        try:
            with open(_LOGFILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def init_log():
    global _LOGFILE
    os.makedirs(LOG_DIR, exist_ok=True)
    _LOGFILE = os.path.join(
        LOG_DIR, "resonance_%s.log" % datetime.datetime.now().strftime("%Y%m%d"))


# ---------------- 交易日校验 ----------------
def latest_trade_date():
    """返回东财上证指数最近一根日K日期（YYYY-MM-DD），失败返回 None。"""
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(KLINE_URL, headers=UA)
            raw = urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "ignore")
            klines = ((json.loads(raw).get("data") or {}).get("klines")) or []
            if klines:
                return klines[-1].split(",")[0]
        except Exception as e:
            log("  ⚠ 交易日接口第%d次失败: %s" % (attempt, str(e)[:120]))
        if attempt < 3:
            time.sleep(4)
    return None


def is_trading_day():
    """周末硬拦；工作日按「最新交易日间隔」容错。
    注意：13:35 属盘中，东财日K接口可能尚未生成当日K线，
    故不能用「最新交易日 == 今天」这种过严判断，否则交易日会被误跳过。
    """
    today = datetime.date.today()
    if today.weekday() >= 5:  # 5=周六 6=周日
        log("  周末（周%s），跳过本次刷新" % ("六" if today.weekday() == 5 else "日"))
        return False

    d = latest_trade_date()
    if d is None:
        log("  ⚠ 无法确认最新交易日（接口连续失败）；今天是工作日，保守放行")
        return True

    try:
        gap = (today - datetime.date.fromisoformat(d)).days
    except ValueError:
        log("  ⚠ 交易日日期解析异常，工作日保守放行")
        return True

    log("  最新交易日: %s | 今天: %s | 间隔 %d 天" % (d, today.isoformat(), gap))
    if gap > 4:  # 长假（春节/国庆等）期间，最新交易日会远早于今天
        log("  长假休市中（间隔>4天），跳过本次刷新")
        return False
    return True


# ---------------- 0 命中兜底清空 ----------------
def clear_block():
    if not os.path.exists(BLOCK):
        log("  GXYX.blk 不存在，无需清空")
        return
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(BLOCK, os.path.join(BACKUP_DIR, "GXYX_empty_%s.blk" % ts))
        tmp = BLOCK + ".tmp"
        with open(tmp, "w", encoding="gbk", newline=""):
            pass
        os.replace(tmp, BLOCK)
        log("  已清空通达信板块「共振优选」（备份至 blk_backup）")
    except Exception as e:
        log("  ⚠ 清空板块失败: %s" % str(e)[:160])


# ---------------- git 操作 ----------------
def git_run(args, timeout=240):
    cmd = [GIT, "-C", ROOT] + args
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
        return cp
    except Exception as e:
        log("  ⚠ git 执行异常: %s" % str(e)[:160])
        return None


def git_changed():
    cp = git_run(["status", "--porcelain", "--", REL_SRC, REL_PLAT], timeout=60)
    if cp is None:
        return True  # 不确定则按有变化处理，宁可多提交
    return bool((cp.stdout or "").strip())


def git_push_all():
    """逐远端推送；push 幂等，无新提交时自动 up-to-date，兼作失败补偿。"""
    ok = True
    cp = git_run(["push", "gitee", "main:main"])
    log("  push gitee main: rc=%s" % (cp.returncode if cp else "异常"))
    ok = ok and bool(cp and cp.returncode == 0)

    cp = git_run(["push", "gitee", "main:master"])
    log("  push gitee master: rc=%s" % (cp.returncode if cp else "异常"))
    ok = ok and bool(cp and cp.returncode == 0)

    cp = git_run(["-c", "core.sshCommand=" + SSH, "push",
                  "github-ssh", "main:refs/heads/main"])
    log("  push github-ssh main: rc=%s" % (cp.returncode if cp else "异常"))
    ok = ok and bool(cp and cp.returncode == 0)
    return ok


def verify_remote():
    local = git_run(["rev-parse", "HEAD"], timeout=60)
    remote = git_run(["-c", "core.sshCommand=" + SSH, "ls-remote",
                      "github-ssh", "refs/heads/main"], timeout=120)
    lh = (local.stdout or "").strip() if local else ""
    rh = ""
    if remote and remote.returncode == 0:
        parts = (remote.stdout or "").split()
        rh = parts[0] if parts else ""
    log("  本地HEAD=%s | GitHub远端=%s | %s" %
        (lh[:12] or "?", rh[:12] or "?", "一致" if lh and lh == rh else "不一致/未校验"))


# ---------------- 主流程 ----------------
def main():
    ap = argparse.ArgumentParser(description="共振优选每日 13:35 自动刷新")
    ap.add_argument("--dry-run", action="store_true", help="预演：不写盘、不推送")
    args = ap.parse_args()

    init_log()
    log("=" * 72)
    log("共振优选每日自动刷新 v1 开始" + ("【预演】" if args.dry_run else "【全执行】"))
    log("=" * 72)

    if not os.path.exists(PICKER):
        log("✗ 找不到选股脚本: %s" % PICKER)
        return 2
    if not os.path.exists(GIT):
        log("✗ 找不到 git: %s" % GIT)
        return 2

    log("步骤1 交易日校验...")
    if not is_trading_day():
        return 0

    log("步骤2 调用共振优选 v2 选股落盘" + ("（预演模式，选股脚本也只打印不写盘）" if args.dry_run else "") + "...")
    try:
        cmd = [sys.executable, PICKER] + (["--dry-run"] if args.dry_run else [])
        cp = subprocess.run(cmd, cwd=BASE,
                            capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=900)
        picker_out = cp.stdout or ""
        for line in picker_out.splitlines():
            log("  | " + line)
        if cp.stderr and cp.stderr.strip():
            log("  stderr: " + cp.stderr.strip()[:400])
        if cp.returncode != 0:
            log("✗ 选股脚本返回码 %s，中止后续步骤" % cp.returncode)
            return 3
        # 数据异常保护：接口限流会导致快照为0，此时 0 命中是假象，
        # 绝不能清空板块/同步空数据，否则误伤上一次的有效结果。
        if "获取快照 0 只" in picker_out:
            log("✗ 东财快照为 0（疑似限流/网络异常），中止：不清空板块、不同步平台")
            return 7
    except Exception as e:
        log("✗ 选股脚本执行异常: %s" % str(e)[:200])
        return 3

    try:
        result = json.load(open(SRC_JSON, encoding="utf-8"))
        rows = result.get("rows", [])
        log("  结果校验: %d 只（%s）" %
            (len(rows), "、".join(r.get("name", "") for r in rows[:6]) or "空"))
        if not isinstance(rows, list):
            raise ValueError("rows 字段类型异常")
    except Exception as e:
        log("✗ 结果 JSON 校验失败: %s" % str(e)[:200])
        return 4

    if args.dry_run:
        log("【预演结束】选股脚本未写盘（上方名单为上次落盘数据）；本脚本未同步平台、未清空板块、未提交推送")
        return 0

    if not rows:
        log("步骤2b 0 命中兜底：清空板块防止过期票残留")
        clear_block()
    else:
        log("步骤2b 有入选，板块已由 v2 脚本写入")

    log("步骤3 同步平台数据 JSON...")
    try:
        os.makedirs(os.path.dirname(PLATFORM_JSON), exist_ok=True)
        shutil.copy2(SRC_JSON, PLATFORM_JSON)
        log("  → %s" % PLATFORM_JSON)
    except Exception as e:
        log("✗ 平台数据同步失败: %s" % str(e)[:200])
        return 5

    log("步骤4 git 逐文件提交与推送...")
    if git_changed():
        a = git_run(["add", REL_SRC], timeout=60)
        b = git_run(["add", REL_PLAT], timeout=60)
        if not (a and b and a.returncode == 0 and b.returncode == 0):
            log("✗ git add 失败，跳过提交")
            return 6
        staged = git_run(["diff", "--cached", "--name-only"], timeout=60)
        log("  暂存区: %s" % ((staged.stdout or "").strip().replace("\n", " ") if staged else "?"))
        names = "、".join(r.get("name", "") for r in rows[:5]) or "空仓"
        msg = "共振优选自动刷新 %s（%d只：%s）" % (
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), len(rows), names)
        c = git_run(["commit", "-m", msg], timeout=120)
        log("  commit rc=%s | %s" % (c.returncode if c else "异常", msg))
    else:
        log("  数据无变化，跳过 commit")

    pushed = git_push_all()
    verify_remote()
    log("完成（推送%s）" % ("成功" if pushed else "存在失败，下次运行将幂等补偿"))
    return 0 if pushed else 1


if __name__ == "__main__":
    sys.exit(main())
