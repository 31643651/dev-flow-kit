# -*- coding: utf-8 -*-
"""audit 命令：五项月检（警告制，正常退出码 0）。"""
from datetime import datetime, timezone
import os
import re

from .util import fail, read_text_if_exists, resolve_from_root, norm_path, path_overlap
from .config import load_config
from . import gitutil as git
from .args import parse_args

DAY_MS = 86400000


def _parse_git_time(value):
    if not value:
        return None
    try:
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp() * 1000.0
    except ValueError:
        return None


def _last_time_ms(git_ctx, rel):
    return _parse_git_time(git_ctx.last_change(rel))


def _max_time_ms(git_ctx, rels):
    if not rels:
        return None
    return _parse_git_time(git_ctx.last_change_many(rels))


def _discover_topics(root, cfg):
    topics = set()

    def list_dir(p):
        try:
            return os.listdir(p)
        except OSError:
            return []

    for name in sorted(list_dir(resolve_from_root(root, cfg["paths"]["specsDir"]))):
        if not name.endswith(".md"):
            continue
        if name.startswith("_") or name == "README.md" or name.endswith(".history.md"):
            continue
        topics.add(name[:-3])
    for name in sorted(list_dir(resolve_from_root(root, cfg["paths"]["contractsDir"]))):
        if name.startswith("_"):
            continue
        m = re.match(r"^(.+)\.contract\.test\.[cm]?[jt]s$", name)
        if m:
            topics.add(m.group(1))
            continue
        m = re.match(r"^test_(.+)_contract\.py$", name)
        if m:
            topics.add(m.group(1))
    for name in sorted(list_dir(resolve_from_root(root, cfg["paths"]["goldensDir"]))):
        if not name.endswith(".json") or name.startswith("_"):
            continue
        topics.add(name[:-5])
    return sorted(topics)


def _contract_rel(cfg, topic):
    base = norm_path(cfg["paths"]["contractsDir"])
    if cfg["language"] == "python":
        return f"{base}/test_{topic}_contract.py"
    return f"{base}/{topic}.contract.test.js"


def _goldens_rel(cfg, topic):
    return f"{norm_path(cfg['paths']['goldensDir'])}/{topic}.json"


def _file_exists(root, rel):
    return os.path.isfile(resolve_from_root(root, rel))


def cmd_audit(root, args):
    opts, pos = parse_args(args)
    if pos:
        fail("audit 不接受参数", 2)
    cfg = load_config(root)
    git_ctx = git.create_context(root)
    is_git = git_ctx.is_git_repo()
    stale_days = cfg["audit"]["staleDays"]
    stale_ms = stale_days * DAY_MS
    topics = _discover_topics(root, cfg)

    specs_dir = resolve_from_root(root, cfg["paths"]["specsDir"])
    spec_topics = []
    try:
        spec_names = sorted(os.listdir(specs_dir))
    except OSError:
        spec_names = []
    for name in spec_names:
        if not name.endswith(".md"):
            continue
        if name.startswith("_") or name == "README.md" or name.endswith(".history.md"):
            continue
        spec_topics.append(name[:-3])

    results = []

    # 1. 新鲜度
    if not is_git:
        results.append({"status": "warn", "title": "新鲜度", "message": "非 git 仓库，跳过新鲜度检查", "lines": []})
    elif not spec_topics:
        results.append({"status": "pass", "title": "新鲜度", "message": "暂无 SPEC 主题", "lines": []})
    else:
        lines = []
        for topic in spec_topics:
            spec_time = _max_time_ms(git_ctx, [
                f"{norm_path(cfg['paths']['specsDir'])}/{topic}.md",
                f"{norm_path(cfg['paths']['specsDir'])}/{topic}.history.md",
            ])
            mapped = (cfg.get("intentMap") or {}).get(topic)
            if isinstance(mapped, list) and mapped:
                prefixes = mapped
            else:
                prefixes = [f"{norm_path(r)}/{topic}" for r in (cfg["paths"].get("sourceRoots") or [])]
            src_time = _max_time_ms(git_ctx, prefixes)
            if spec_time is None:
                if src_time is not None:
                    lines.append(f"主题 {topic}: SPEC/history 尚无提交记录")
                continue
            if src_time is None:
                continue
            if src_time - spec_time > stale_ms:
                days = int((src_time - spec_time) // DAY_MS)
                lines.append(f"主题 {topic}: 源码最后更新晚于 SPEC/history {days} 天（阈值 {stale_days}）")
        if lines:
            results.append({"status": "warn", "title": "新鲜度", "message": f"发现 {len(lines)} 项警告", "lines": lines})
        else:
            results.append({"status": "pass", "title": "新鲜度", "message": f"检查 {len(spec_topics)} 个主题", "lines": []})

    # 2. 契约存在性
    if not topics:
        results.append({"status": "pass", "title": "契约存在性", "message": "暂无主题", "lines": []})
    else:
        missing = [_contract_rel(cfg, t) for t in topics if not _file_exists(root, _contract_rel(cfg, t))]
        if missing:
            results.append({"status": "warn", "title": "契约存在性", "message": f"缺少 {len(missing)} 个契约测试", "lines": missing})
        else:
            results.append({"status": "pass", "title": "契约存在性", "message": f"全部 {len(topics)} 个主题均有契约测试", "lines": []})

    # 3. goldens 与契约脱节
    if not topics:
        results.append({"status": "pass", "title": "goldens 与契约", "message": "暂无主题", "lines": []})
    else:
        lines = []
        for topic in topics:
            c_rel = _contract_rel(cfg, topic)
            g_rel = _goldens_rel(cfg, topic)
            c_exists = _file_exists(root, c_rel)
            g_exists = _file_exists(root, g_rel)
            if not c_exists or not g_exists:
                which = []
                if not c_exists:
                    which.append("契约测试")
                if not g_exists:
                    which.append("goldens")
                lines.append(f"主题 {topic}: 缺少 {'、'.join(which)}")
                continue
            if not is_git:
                continue
            c_time = _last_time_ms(git_ctx, c_rel)
            g_time = _last_time_ms(git_ctx, g_rel)
            if c_time is None or g_time is None:
                lines.append(f"主题 {topic}: 缺少提交时间，无法对比（可能尚未提交）")
                continue
            diff = abs(g_time - c_time)
            if diff > stale_ms:
                lines.append(f"主题 {topic}: goldens 与契约最后提交相差 {int(diff // DAY_MS)} 天（阈值 {stale_days}）")
        if not is_git:
            if lines:
                results.append({"status": "warn", "title": "goldens 与契约", "message": "非 git 仓库，仅检查文件完整性", "lines": lines})
            else:
                results.append({"status": "warn", "title": "goldens 与契约", "message": "非 git 仓库，跳过提交时间对比", "lines": []})
        elif lines:
            results.append({"status": "warn", "title": "goldens 与契约", "message": f"发现 {len(lines)} 项警告", "lines": lines})
        else:
            results.append({"status": "pass", "title": "goldens 与契约", "message": "一致", "lines": []})

    # 4. ADR 编号
    adr_full = resolve_from_root(root, cfg["paths"]["adrDir"])
    try:
        adr_names = sorted(os.listdir(adr_full))
    except OSError:
        adr_names = []
    adr_nums = {}
    for name in adr_names:
        m = re.match(r"^([0-9]{4})-.*\.md$", name)
        if not m:
            continue
        num = int(m.group(1), 10)
        adr_nums.setdefault(num, []).append(name)
    if not adr_nums:
        results.append({"status": "pass", "title": "ADR 编号", "message": "暂无 ADR", "lines": []})
    else:
        lines = []
        for num, names in adr_nums.items():
            if len(names) > 1:
                lines.append(f"ADR 编号重复：{str(num).zfill(4)}（{', '.join(names)}）")
        sorted_nums = sorted(adr_nums.keys())
        expected = 1
        for num in sorted_nums:
            if num < expected:
                lines.append(f"ADR 编号非法：{str(num).zfill(4)}")
            elif num > expected:
                lines.append(f"ADR 编号跳号：缺少 {str(expected).zfill(4)} 至 {str(num - 1).zfill(4)}")
            expected = num + 1
        if lines:
            results.append({"status": "warn", "title": "ADR 编号", "message": f"发现 {len(lines)} 项编号问题", "lines": lines})
        else:
            results.append({"status": "pass", "title": "ADR 编号", "message": f"连续（共 {len(sorted_nums)} 个）", "lines": []})

    # 5. 映射覆盖
    shared = set(cfg["audit"].get("sharedExceptions") or [])
    prefixes = []
    for arr in (cfg.get("intentMap") or {}).values():
        for p in arr or []:
            prefixes.append(p)
    coverage_lines = []
    checked_any = False
    for src_root in cfg["paths"].get("sourceRoots") or []:
        directory = resolve_from_root(root, src_root)
        if not os.path.isdir(directory):
            continue
        checked_any = True
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            entries = []
        for name in entries:
            if name in shared:
                continue
            rel = f"{norm_path(src_root)}/{name}"
            if not any(path_overlap(p, rel) for p in prefixes):
                coverage_lines.append(f"未映射源码：{rel}")
    if not checked_any:
        results.append({"status": "pass", "title": "映射覆盖", "message": "未发现源码目录，跳过", "lines": []})
    elif coverage_lines:
        results.append({"status": "warn", "title": "映射覆盖", "message": f"发现 {len(coverage_lines)} 个未映射顶层项", "lines": coverage_lines})
    else:
        results.append({"status": "pass", "title": "映射覆盖", "message": "intentMap 覆盖完整", "lines": []})

    print("dev-flow-kit 审计（警告制）")
    warn_count = 0
    for i, r in enumerate(results):
        if r["status"] == "warn":
            warn_count += 1
        label = "警告" if r["status"] == "warn" else "通过"
        print(f"[{label}] {i + 1}. {r['title']}: {r['message']}")
        for line in r["lines"]:
            print(f"  - {line}")
    print(f"审计完成：警告 {warn_count} 项")
    return 0
