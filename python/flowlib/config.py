# -*- coding: utf-8 -*-
"""配置加载、默认值与结构校验。"""
import copy
import json
import os

from .util import fail, is_date_str


def default_config(lang="node"):
    is_py = lang == "python"
    return {
        "version": 1,
        "language": "python" if is_py else "node",
        "paths": {
            "tasksDir": "tasks",
            "currentTaskFile": "CURRENT_TASK.md",
            "specsDir": "docs/specs",
            "adrDir": "docs/adr",
            "testsDir": "tests" if is_py else "test",
            "contractsDir": "tests/contracts" if is_py else "test/contracts",
            "goldensDir": "tests/contracts/goldens" if is_py else "test/contracts/goldens",
            "flowDir": ".flow",
            "requirementsFile": "docs/flow/requirements.md",
            "sourceRoots": ["src"],
        },
        "commands": {
            "test": (
                ["{python}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]
                if is_py else ["{node}", "--test"]
            ),
            "fastTest": [],
            "uiCheck": [],
        },
        "docsMap": [],
        "checks": [],
        "intentMap": {},
        "scope": {
            "allowPaths": ["docs/", "README.md", "AGENTS.md", "CHANGELOG.md", "flow.config.json"],
        },
        "behavior": {"deletionThreshold": 10},
        "archive": {"afterDays": 7},
        "ledger": {"intentRequiredSince": "2026-10-05"},
        "audit": {"staleDays": 30, "sharedExceptions": ["common", "shared", "utils", "lib"]},
        "hooks": {"allowLedgerOnly": False},
        "run": {"defaultTimeout": 60},
    }


def _is_obj(v):
    return isinstance(v, dict)


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_str_list(value, label):
    if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
        raise ValueError(f"{label} 必须是字符串数组")


def normalize_config(raw):
    if not _is_obj(raw):
        raise ValueError("配置根必须是 JSON 对象")
    if "version" in raw and raw["version"] != 1:
        raise ValueError("version 必须为 1")
    language = raw.get("language", "node")
    if language not in ("node", "python"):
        raise ValueError("language 只能是 node 或 python")
    cfg = copy.deepcopy(default_config(language))

    if "paths" in raw:
        paths = raw["paths"]
        if not _is_obj(paths):
            raise ValueError("paths 必须是对象")
        for key in cfg["paths"]:
            if key not in paths:
                continue
            val = paths[key]
            if key == "sourceRoots":
                _check_str_list(val, "paths.sourceRoots")
                cfg["paths"][key] = list(val)
            else:
                if not isinstance(val, str) or not val.strip():
                    raise ValueError(f"paths.{key} 必须是非空字符串")
                cfg["paths"][key] = val

    if "commands" in raw:
        commands = raw["commands"]
        if not _is_obj(commands):
            raise ValueError("commands 必须是对象")
        for key in ("test", "fastTest", "uiCheck"):
            if key not in commands:
                continue
            _check_str_list(commands[key], f"commands.{key}")
            cfg["commands"][key] = list(commands[key])

    if "docsMap" in raw:
        rules = raw["docsMap"]
        if not isinstance(rules, list):
            raise ValueError("docsMap 必须是数组")
        out_rules = []
        for idx, rule in enumerate(rules):
            if not _is_obj(rule) or not isinstance(rule.get("match"), str) or not rule["match"].strip():
                raise ValueError(f"docsMap[{idx}].match 必须是非空字符串")
            out = {"match": rule["match"], "requireChanged": [], "requiredDocs": []}
            if "requireChanged" in rule:
                _check_str_list(rule["requireChanged"], f"docsMap[{idx}].requireChanged")
                out["requireChanged"] = list(rule["requireChanged"])
            if "requiredDocs" in rule:
                _check_str_list(rule["requiredDocs"], f"docsMap[{idx}].requiredDocs")
                out["requiredDocs"] = list(rule["requiredDocs"])
            out_rules.append(out)
        cfg["docsMap"] = out_rules

    if "checks" in raw:
        items = raw["checks"]
        if not isinstance(items, list):
            raise ValueError("checks 必须是数组")
        out_checks = []
        for idx, item in enumerate(items):
            if not _is_obj(item) or not isinstance(item.get("name"), str) or not item["name"].strip():
                raise ValueError(f"checks[{idx}].name 必须是非空字符串")
            cmd = item.get("command")
            if not isinstance(cmd, list) or len(cmd) == 0 or any(not isinstance(x, str) for x in cmd):
                raise ValueError(f"checks[{idx}].command 必须是非空字符串数组")
            out = {"name": item["name"], "command": list(cmd)}
            if "fast" in item:
                if not isinstance(item["fast"], bool):
                    raise ValueError(f"checks[{idx}].fast 必须是布尔值")
                out["fast"] = item["fast"]
            out_checks.append(out)
        cfg["checks"] = out_checks

    if "intentMap" in raw:
        intent_map = raw["intentMap"]
        if not _is_obj(intent_map):
            raise ValueError("intentMap 必须是对象")
        for topic, prefixes in intent_map.items():
            _check_str_list(prefixes, f"intentMap.{topic}")
            cfg["intentMap"][topic] = list(prefixes)

    if "scope" in raw:
        scope = raw["scope"]
        if not _is_obj(scope):
            raise ValueError("scope 必须是对象")
        if "allowPaths" in scope:
            _check_str_list(scope["allowPaths"], "scope.allowPaths")
            cfg["scope"]["allowPaths"] = list(scope["allowPaths"])

    if "behavior" in raw:
        behavior = raw["behavior"]
        if not _is_obj(behavior):
            raise ValueError("behavior 必须是对象")
        if "deletionThreshold" in behavior:
            n = behavior["deletionThreshold"]
            if not _is_number(n) or n < 0:
                raise ValueError("behavior.deletionThreshold 必须是非负数字")
            cfg["behavior"]["deletionThreshold"] = n

    if "archive" in raw:
        archive = raw["archive"]
        if not _is_obj(archive):
            raise ValueError("archive 必须是对象")
        if "afterDays" in archive:
            n = archive["afterDays"]
            if not _is_number(n) or n < 0:
                raise ValueError("archive.afterDays 必须是非负数字")
            cfg["archive"]["afterDays"] = n

    if "ledger" in raw:
        ledger = raw["ledger"]
        if not _is_obj(ledger):
            raise ValueError("ledger 必须是对象")
        if "intentRequiredSince" in ledger:
            if not is_date_str(ledger["intentRequiredSince"]):
                raise ValueError("ledger.intentRequiredSince 必须是 YYYY-MM-DD")
            cfg["ledger"]["intentRequiredSince"] = ledger["intentRequiredSince"]

    if "audit" in raw:
        audit = raw["audit"]
        if not _is_obj(audit):
            raise ValueError("audit 必须是对象")
        if "staleDays" in audit:
            n = audit["staleDays"]
            if not _is_number(n) or n < 0:
                raise ValueError("audit.staleDays 必须是非负数字")
            cfg["audit"]["staleDays"] = n
        if "sharedExceptions" in audit:
            _check_str_list(audit["sharedExceptions"], "audit.sharedExceptions")
            cfg["audit"]["sharedExceptions"] = list(audit["sharedExceptions"])

    if "hooks" in raw:
        hooks = raw["hooks"]
        if not _is_obj(hooks):
            raise ValueError("hooks 必须是对象")
        if "allowLedgerOnly" in hooks:
            if not isinstance(hooks["allowLedgerOnly"], bool):
                raise ValueError("hooks.allowLedgerOnly 必须是布尔值")
            cfg["hooks"]["allowLedgerOnly"] = hooks["allowLedgerOnly"]

    if "run" in raw:
        run_cfg = raw["run"]
        if not _is_obj(run_cfg):
            raise ValueError("run 必须是对象")
        if "defaultTimeout" in run_cfg:
            n = run_cfg["defaultTimeout"]
            if not _is_number(n) or n <= 0:
                raise ValueError("run.defaultTimeout 必须是正数")
            cfg["run"]["defaultTimeout"] = n

    return cfg


def config_path(root):
    return os.path.join(root, "flow.config.json")


def load_config(root):
    file = config_path(root)
    if not os.path.exists(file):
        fail("未找到 flow.config.json，请先运行 flow init", 2)
    try:
        with open(file, "r", encoding="utf-8", errors="replace") as f:
            raw = json.loads(f.read())
    except Exception as e:
        fail(f"flow.config.json 解析失败：{e}", 2)
    try:
        return normalize_config(raw)
    except Exception as e:
        fail(f"flow.config.json 无效：{e}", 2)


def try_load_config(root):
    file = config_path(root)
    if not os.path.exists(file):
        return {"config": default_config("node"), "exists": False, "error": "未找到 flow.config.json"}
    try:
        with open(file, "r", encoding="utf-8", errors="replace") as f:
            raw = json.loads(f.read())
        return {"config": normalize_config(raw), "exists": True, "error": None}
    except Exception as e:
        return {"config": default_config("node"), "exists": True, "error": str(e)}
