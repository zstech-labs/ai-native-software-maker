#!/usr/bin/env python3
"""Self-test baseline for the ai-native-software-maker skill (S-01) and the
multi-platform prompt consistency checker (S-06).

Runs from a clone of this repository (English source of truth) or from the
authoring workspace where `github-release/` sits next to the Chinese source
directory `AI-Native-Software-Maker/`. Pure standard library, no third-party
packages, no network access.

Usage:
    python3 scripts/check_skill.py              # run all checks
    python3 scripts/check_skill.py --only prompts   # prompt consistency only (S-06)
    python3 scripts/check_skill.py --only CHK-05    # one check
    python3 scripts/check_skill.py --json       # machine-readable report
    python3 scripts/check_skill.py --quiet      # failures and summary only

Exit code: 0 when every non-skipped check passes, 1 otherwise.

Checks:
    CHK-01  frontmatter fields, version and name annotations
    CHK-02  six stages and named disciplines present (ZH and EN)
    CHK-03  references inventory and its listing in SKILL.md
    CHK-04  prompt files present, iron rules present and numbered in sequence
    CHK-05  iron rules identical across the three platforms (except 5/6/10)
    CHK-06  every prompt names every rule anchor
    CHK-07  prompt language parity (section and iron-rule counts)
    CHK-08  README version and single-source-of-truth table
    CHK-09  CHANGELOG has an entry for the current version
    CHK-10  expert pack and marketplaces carry the current version
    CHK-11  installed copies match the source tree
    CHK-12  packaged artifacts contain the current version and references
    CHK-13  markdown hygiene (fences, placeholders, non-empty files)
"""

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ZH_ROOT = REPO.parent / "AI-Native-Software-Maker"
WORKSPACE = ZH_ROOT.exists() and (ZH_ROOT / "SKILL.md").exists()
ASSET_ROOT = REPO.parent

ZH_PROMPTS = ["doubao-prompt.md", "local-agent-prompt.md", "qwen-prompt.md"]
EN_PROMPTS = ["doubao-prompt.md", "local-agent-prompt.md", "qwen-prompt.md"]
# Iron rules that are allowed to differ between the three platforms
# (5/6 describe how code and docs are delivered; 10 names the runtime channel per platform).
PLATFORM_SPECIFIC_RULES = {5, 6, 10}

ZH_ANCHORS = [
    "需求确认单",
    "实现主张",
    "取值回流",
    "运行通道",
    "运行时约束表",
    "真实通道冒烟",
    "真实环境",
    "未验证",
    "Must 需求",
    "行为级",
    "根因",
    "版本号",
    "UAT",
    "轻量模式",
]
EN_ANCHORS = [
    "Requirements Confirmation Sheet",
    "implementation claim",
    "value-flow-back",
    "runtime channel",
    "runtime-constraint",
    "real environment",
    "unverified",
    "Must requirement",
    "behavior-level",
    "root cause",
    "version number",
    "UAT",
    "lightweight mode",
]

ZH_STAGES = [f"## 阶段 {i}" for i in range(1, 7)]
EN_STAGES = [f"## Stage {i}" for i in range(1, 7)]
ZH_DISCIPLINES = [
    "诚实原则",
    "输出去重纪律",
    "控件选择纪律",
    "取值回流纪律",
    "运行通道纪律",
    "真实通道冒烟纪律",
    "轻量模式",
    "适用场景与边界",
]
EN_DISCIPLINES = [
    "Honesty principle",
    "No-duplicate output discipline",
    "Control-selection discipline",
    "Value-flow-back discipline",
    "Runtime-channel discipline",
    "Real-channel smoke discipline",
    "Lightweight mode",
    "When to use and when not to",
]

EXPERT_REL = Path("专家上架") / "ai-native-software-maker"
COPY_PATHS = [
    Path.home() / ".workbuddy" / "skills" / "ai-native-software-maker",
    Path.home() / "workbuddy" / "skill" / "ai-native-software-maker",
    EXPERT_REL / "skills" / "ai-native-software-maker",
    Path.home() / ".workbuddy" / "plugins" / "marketplaces" / "my-experts"
    / "plugins" / "ai-native-software-maker" / "skills" / "ai-native-software-maker",
    Path.home() / ".workbuddy" / "plugins" / "marketplaces" / "experts"
    / "plugins" / "ai-native-software-maker" / "skills" / "ai-native-software-maker",
]
MARKETPLACE_JSON = [
    Path.home() / ".workbuddy" / "plugins" / "marketplaces" / "my-experts"
    / ".codebuddy-plugin" / "marketplace.json",
    Path.home() / ".workbuddy" / "plugins" / "marketplaces" / "experts"
    / ".codebuddy-plugin" / "marketplace.json",
]

RESULT_PASS = "PASS"
RESULT_FAIL = "FAIL"
RESULT_SKIP = "SKIP"


class Report:
    def __init__(self):
        self.rows = []

    def add(self, cid, title, status, details=None):
        self.rows.append(
            {
                "id": cid,
                "title": title,
                "status": status,
                "details": list(details or []),
            }
        )

    def failed(self):
        return [r for r in self.rows if r["status"] == RESULT_FAIL]


def parse_frontmatter(text):
    """Return the simple key: value pairs of a YAML front matter block."""
    if not text.startswith("---"):
        return {}
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return {}
    data = {}
    for line in m.group(1).splitlines():
        if not line or line.startswith((" ", "\t", "#")):
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            data[k.strip()] = v.strip()
    return data


def read(p):
    return p.read_text(encoding="utf-8")


def iron_rules(text, zh=True):
    """Return [(number, text)] of the iron-rule section, in order."""
    marker = "# 铁律" if zh else "# Iron rules"
    idx = text.find(marker)
    if idx < 0:
        return []
    body = text[idx + len(marker):]
    # stop at the next level-1 heading if any
    nxt = re.search(r"^# ", body, re.M)
    if nxt:
        body = body[: nxt.start()]
    out = []
    for line in body.splitlines():
        m = re.match(r"^(\d+)\.\s+(.*)$", line.strip())
        if m:
            out.append((int(m.group(1)), m.group(2).strip()))
    return out


def fences_balanced(text):
    return text.count("```") % 2 == 0


def check_hygiene(paths):
    problems = []
    for p in paths:
        if not p.exists():
            continue
        t = read(p)
        if not t.strip():
            problems.append(f"{p.name}: empty file")
        if not fences_balanced(t):
            problems.append(f"{p.name}: unbalanced code fences")
        for bad in ("TODO", "TBD", "FIXME"):
            # Only flag placeholder usage (start of a line or followed by a colon),
            # not prose that talks about placeholder markers.
            if re.search(rf"^[ \t]*{bad}\b|{bad}[：:]", t, re.M):
                problems.append(f"{p.name}: placeholder marker {bad}")
    return problems


def check_examples(fm, prefix, problems):
    """examples_zh / examples_en are optional; when present they must be a
    single-line list of 1-3 non-empty strings (the platform rejects a 4th)."""
    for k in ("examples_zh", "examples_en"):
        if k not in fm:
            continue
        try:
            items = json.loads(fm[k])
        except Exception:
            problems.append(f"{prefix} {k} is not a single-line string list")
            continue
        if (not isinstance(items, list) or not (1 <= len(items) <= 3)
                or not all(isinstance(x, str) and x.strip() for x in items)):
            problems.append(f"{prefix} {k} must hold 1-3 non-empty strings")


def main():
    ap = argparse.ArgumentParser(description="Self-check for ai-native-software-maker")
    ap.add_argument("--only", default="", help="'prompts' or a check id such as CHK-05")
    ap.add_argument("--json", action="store_true", help="print a JSON report")
    ap.add_argument("--quiet", action="store_true", help="print failures and summary only")
    args = ap.parse_args()

    rep = Report()
    en_skill = REPO / "SKILL.md"
    zh_skill = ZH_ROOT / "SKILL.md"

    if not en_skill.exists():
        print("FATAL: SKILL.md not found next to scripts/", file=sys.stderr)
        return 2
    en_text = read(en_skill)
    en_fm = parse_frontmatter(en_text)
    zh_text = read(zh_skill) if WORKSPACE else ""
    zh_fm = parse_frontmatter(zh_text) if WORKSPACE else {}
    version = en_fm.get("version", "")

    def add(cid, title, ok, details, fail_details=None):
        rep.add(cid, title, RESULT_PASS if ok else RESULT_FAIL,
                details if ok else (fail_details or details))

    # CHK-01 frontmatter
    d = []
    problems = []
    if not re.match(r"^\d+\.\d+\.\d+$", version):
        problems.append(f"EN version is not semver: {version!r}")
    for k in ("name", "name_zh", "name_en", "displayName", "display_name",
                  "display_name_en", "author", "description",
                  "description_zh", "description_en", "metadata"):
        if k not in en_fm:
            problems.append(f"EN missing field: {k}")
    d.append(f"EN version {version}")
    check_examples(en_fm, "EN", problems)
    if en_fm.get("display_name") and en_fm.get("name_zh") and en_fm["display_name"] != en_fm["name_zh"]:
        problems.append("EN display_name != name_zh")
    if WORKSPACE:
        if zh_fm.get("version") != version:
            problems.append(f"ZH version {zh_fm.get('version')!r} != EN {version!r}")
        for k in ("name", "name_zh", "name_en", "displayName", "display_name",
                  "display_name_en", "author", "description",
                  "description_zh", "description_en", "metadata"):
            if k not in zh_fm:
                problems.append(f"ZH missing field: {k}")
        d.append(f"ZH version {zh_fm.get('version')}")
        check_examples(zh_fm, "ZH", problems)
        if zh_fm.get("display_name") and zh_fm.get("name_zh") and zh_fm["display_name"] != zh_fm["name_zh"]:
            problems.append("ZH display_name != name_zh")
    add("CHK-01", "frontmatter fields and version", not problems,
        d or ["EN only"], problems)

    # CHK-02 stages and named disciplines
    problems = []
    d = []
    for title in ZH_STAGES + ZH_DISCIPLINES:
        if WORKSPACE and title not in zh_text:
            problems.append(f"ZH missing: {title}")
    for title in EN_STAGES + EN_DISCIPLINES:
        if title not in en_text:
            problems.append(f"EN missing: {title}")
    d.append(f"{len(EN_STAGES)} stages, {len(EN_DISCIPLINES)} disciplines")
    add("CHK-02", "six stages and named disciplines present", not problems, d, problems)

    # CHK-03 references inventory and listing
    problems = []
    d = []
    for lang, root, skill_text, list_heading in (
        ("ZH", ZH_ROOT, zh_text, "## 资源"),
        ("EN", REPO, en_text, "## Resources"),
    ):
        if lang == "ZH" and not WORKSPACE:
            continue
        ref_dir = root / "references"
        files = sorted(p.name for p in ref_dir.glob("*.md")) if ref_dir.exists() else []
        if not files:
            problems.append(f"{lang}: no references/*.md")
            continue
        idx = skill_text.find(list_heading)
        tail = skill_text[idx:] if idx >= 0 else ""
        for f in files:
            if f not in tail:
                problems.append(f"{lang}: reference not listed in SKILL: {f}")
        d.append(f"{lang} {len(files)} references: {', '.join(files)}")
    add("CHK-03", "references inventory and listing", not problems, d, problems)

    # CHK-04 prompts exist, iron rules numbered in sequence
    problems = []
    d = []
    counts = {}
    for lang, root, names in (
        ("ZH", ZH_ROOT / "prompts", ZH_PROMPTS),
        ("EN", REPO / "prompts", EN_PROMPTS),
    ):
        if lang == "ZH" and not WORKSPACE:
            continue
        for name in names:
            p = root / name
            if not p.exists():
                problems.append(f"{lang}: missing prompt {name}")
                continue
            rules = iron_rules(read(p), zh=(lang == "ZH"))
            nums = [n for n, _ in rules]
            counts[(lang, name)] = len(nums)
            if not nums:
                problems.append(f"{lang}/{name}: no iron rules found")
                continue
            if nums != list(range(1, len(nums) + 1)):
                problems.append(f"{lang}/{name}: iron rule numbers not consecutive: {nums}")
            d.append(f"{lang}/{name}: {len(nums)} rules")
    add("CHK-04", "prompts present and iron rules numbered", not problems, d, problems)

    # CHK-05 iron rules identical across platforms
    problems = []
    d = []
    for lang, root, names in (
        ("ZH", ZH_ROOT / "prompts", ZH_PROMPTS),
        ("EN", REPO / "prompts", EN_PROMPTS),
    ):
        if lang == "ZH" and not WORKSPACE:
            continue
        tables = {}
        for name in names:
            p = root / name
            if p.exists():
                rules = iron_rules(read(p), zh=(lang == "ZH"))
                if rules:
                    tables[name] = dict(rules)
        if len(tables) < 2:
            problems.append(f"{lang}: fewer than two prompts with iron rules")
            continue
        base_name = names[0]
        base = tables.get(base_name)
        if not base:
            problems.append(f"{lang}: {base_name} has no iron rules")
            continue
        for name, tb in tables.items():
            if name == base_name:
                continue
            if set(tb) != set(base):
                problems.append(f"{lang}: {name} iron rule set differs from {base_name}")
            for n in sorted(set(tb) & set(base)):
                if n in PLATFORM_SPECIFIC_RULES:
                    continue
                if tb[n] != base[n]:
                    problems.append(
                        f"{lang}: rule {n} differs between {base_name} and {name}"
                    )
        if not problems:
            d.append(f"{lang}: {len(tables)} prompts, rules 1-{len(base)} aligned (except 5/6/10)")
    add("CHK-05", "iron rules identical across platforms", not problems, d, problems)

    # CHK-06 anchor coverage per prompt
    problems = []
    d = []
    for lang, root, names, anchors in (
        ("ZH", ZH_ROOT / "prompts", ZH_PROMPTS, ZH_ANCHORS),
        ("EN", REPO / "prompts", EN_PROMPTS, EN_ANCHORS),
    ):
        if lang == "ZH" and not WORKSPACE:
            continue
        for name in names:
            p = root / name
            if not p.exists():
                continue
            low = read(p).lower()
            missing = [a for a in anchors if a.lower() not in low]
            if missing:
                problems.append(f"{lang}/{name}: missing anchors: {', '.join(missing)}")
            else:
                d.append(f"{lang}/{name}: {len(anchors)}/{len(anchors)} anchors")
    add("CHK-06", "rule anchors covered in every prompt", not problems, d, problems)

    # CHK-07 prompt language parity
    problems = []
    d = []
    if WORKSPACE:
        def sections(text, zh):
            pat = r"^## 阶段 \d" if zh else r"^## Stage \d"
            return len(re.findall(pat, text, re.M))
        for name in ZH_PROMPTS:
            zp, ep = ZH_ROOT / "prompts" / name, REPO / "prompts" / name
            if not (zp.exists() and ep.exists()):
                continue
            zs, es = sections(read(zp), True), sections(read(ep), False)
            if zs != es or zs != 6:
                problems.append(f"{name}: stage sections ZH {zs} vs EN {es}")
            zr = len(iron_rules(read(zp), zh=True))
            er = len(iron_rules(read(ep), zh=False))
            if zr != er:
                problems.append(f"{name}: iron rules ZH {zr} vs EN {er}")
            d.append(f"{name}: 6 stages, {zr} rules in both languages")
    else:
        d.append("EN only; ZH parity skipped")
    add("CHK-07", "prompt language parity", not problems, d, problems)

    # CHK-08 README version and single-source table
    problems = []
    d = []
    en_readme = REPO / "README.md"
    if en_readme.exists():
        t = read(en_readme)
        if f"Current version: **v{version}**" not in t:
            problems.append("EN README Current version line does not match SKILL version")
        if "Single source of truth for rules" not in t:
            problems.append("EN README lacks single-source-of-truth table")
    else:
        problems.append("EN README.md missing")
    if WORKSPACE:
        zh_readme = ZH_ROOT / "README.md"
        if zh_readme.exists():
            t = read(zh_readme)
            if "规则真源与维护" not in t:
                problems.append("ZH README lacks 规则真源与维护 table")
        else:
            problems.append("ZH README.md missing")
    d.append(f"version {version}; single-source table present")
    add("CHK-08", "README version and single-source table", not problems, d, problems)

    # CHK-09 CHANGELOG entry
    problems = []
    d = []
    cl = REPO / "CHANGELOG.md"
    if cl.exists() and f"## [{version}]" in read(cl):
        d.append(f"CHANGELOG has [ {version} ]")
    else:
        problems.append(f"CHANGELOG has no section for {version}")
    add("CHK-09", "CHANGELOG entry for current version", not problems, d, problems)

    # CHK-10 expert pack and marketplaces
    problems = []
    d = []
    exp = ASSET_ROOT / EXPERT_REL
    if (exp / ".codebuddy-plugin" / "plugin.json").exists():
        try:
            pj = json.loads(read(exp / ".codebuddy-plugin" / "plugin.json"))
            if pj.get("version") != version:
                problems.append(
                    f"expert plugin.json version {pj.get('version')!r} != {version!r}"
                )
            else:
                d.append(f"expert plugin.json {version}")
        except Exception as e:  # noqa: BLE001
            problems.append(f"expert plugin.json unreadable: {e}")
        agent = exp / "agents" / "ai-native-software-maker.md"
        if not agent.exists() or len(read(agent)) < 500:
            problems.append("expert agents prompt missing or too short")
    else:
        d.append("expert pack not present here; skipped")
    for mp in MARKETPLACE_JSON:
        if mp.exists():
            try:
                j = json.loads(read(mp))
                for item in j.get("plugins", []):
                    if item.get("name") == "ai-native-software-maker":
                        if item.get("version") != version:
                            problems.append(
                                f"{mp.name} ({mp.parent.parent.name}) lists {item.get('version')!r}"
                            )
                        else:
                            d.append(f"{mp.parent.parent.name} marketplace {version}")
            except Exception as e:  # noqa: BLE001
                problems.append(f"{mp} unreadable: {e}")
    add("CHK-10", "expert pack and marketplaces carry current version", not problems, d, problems)

    # CHK-11 installed copies
    problems = []
    d = []
    if WORKSPACE:
        def tree(root):
            root = Path(root)
            files = {}
            for rel in ("SKILL.md", "README.md", "LICENSE"):
                p = root / rel
                if p.exists():
                    files[rel] = p.read_bytes()
            for sub in ("prompts", "references"):
                sd = root / sub
                if sd.exists():
                    for p in sorted(sd.glob("*.md")):
                        files[f"{sub}/{p.name}"] = p.read_bytes()
            return files

        src = tree(ZH_ROOT)
        seen = 0
        for cp in COPY_PATHS:
            cp = cp if cp.is_absolute() else (ASSET_ROOT / cp)
            if not (cp / "SKILL.md").exists():
                continue
            seen += 1
            dst = tree(cp)
            if set(dst) != set(src):
                problems.append(
                    f"copy {cp.name}: files differ "
                    f"(missing {sorted(set(src) - set(dst))}, extra {sorted(set(dst) - set(src))})"
                )
            else:
                diff = [k for k in src if src[k] != dst[k]]
                if diff:
                    problems.append(f"copy {cp}: stale {diff}")
        if seen:
            d.append(f"{seen} copies identical to source")
        else:
            d.append("no installed copies found; skipped")
    else:
        d.append("repo mode; copies skipped")
    add("CHK-11", "installed copies match the source tree", not problems, d, problems)

    # CHK-12 packaged artifacts
    problems = []
    d = []
    if WORKSPACE:
        names = {
            "AI-Native-Software-Maker.skill",
            "wb-ai-native-software-maker.zip",
            f"ai-native-software-maker-v{version}.zip",
            "专家上架/ai-native-software-maker.zip",
            "专家上架/ai-native-software-maker/skills/ai-native-software-maker.zip",
        }
        src_md = {p.name for p in (ZH_ROOT / "references").glob("*.md")}
        src_md |= {p.name for p in (ZH_ROOT / "prompts").glob("*.md")}
        for rel in sorted(names):
            p = ASSET_ROOT / rel if not rel.startswith("专家上架") else ASSET_ROOT / rel
            if not p.exists():
                problems.append(f"missing artifact: {rel}")
                continue
            try:
                with zipfile.ZipFile(p) as z:
                    bad = z.testzip()
                    if bad:
                        problems.append(f"{rel}: corrupted entry {bad}")
                        continue
                    entries = z.namelist()
                    skill_entries = [n for n in entries if n.endswith("SKILL.md")]
                    zip_version = None
                    for n in skill_entries:
                        v = parse_frontmatter(z.read(n).decode("utf-8", "replace")).get("version")
                        if v:
                            zip_version = v
                            break
                    if zip_version != version:
                        problems.append(f"{rel}: SKILL version {zip_version!r} != {version!r}")
                    basenames = {n.rsplit("/", 1)[-1] for n in entries if n.endswith(".md")}
                    missing = sorted(src_md - basenames)
                    if missing:
                        problems.append(f"{rel}: missing markdown: {missing}")
                    else:
                        d.append(f"{rel}: {len(entries)} entries, v{zip_version}")
            except zipfile.BadZipFile:
                problems.append(f"{rel}: not a valid zip")
    else:
        d.append("repo mode; artifacts skipped")
    add("CHK-12", "packaged artifacts carry current version", not problems, d, problems)

    # CHK-13 markdown hygiene
    md_paths = [en_skill, REPO / "README.md", REPO / "CHANGELOG.md"]
    md_paths += sorted((REPO / "references").glob("*.md"))
    md_paths += sorted((REPO / "prompts").glob("*.md"))
    if WORKSPACE:
        md_paths += [zh_skill, ZH_ROOT / "README.md"]
        md_paths += sorted((ZH_ROOT / "references").glob("*.md"))
        md_paths += sorted((ZH_ROOT / "prompts").glob("*.md"))
    problems = check_hygiene(md_paths)
    d = [f"{len(md_paths)} markdown files checked"]
    add("CHK-13", "markdown hygiene", not problems, d, problems)

    # Filtering for --only
    selected = rep.rows
    if args.only:
        if args.only == "prompts":
            ids = {"CHK-04", "CHK-05", "CHK-06", "CHK-07"}
            selected = [r for r in rep.rows if r["id"] in ids]
        else:
            selected = [r for r in rep.rows if r["id"].lower() == args.only.lower()]

    failed = [r for r in selected if r["status"] == RESULT_FAIL]
    if args.json:
        print(json.dumps(
            {
                "mode": "workspace" if WORKSPACE else "repo",
                "version": version,
                "checks": selected,
                "passed": len(selected) - len(failed),
                "failed": len(failed),
            },
            ensure_ascii=False, indent=2,
        ))
    else:
        print(f"ai-native-software-maker self-check  "
              f"mode={'workspace' if WORKSPACE else 'repo'}  version={version}")
        for r in selected:
            if args.quiet and r["status"] != RESULT_FAIL:
                continue
            print(f"[{r['status']}] {r['id']}  {r['title']}")
            for line in r["details"]:
                print(f"        - {line}")
        print(f"\nSummary: {len(selected) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
