"""拆稿前的只读对账。预览、写入和确认使用同一份输入快照和拟写内容。"""
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path

from lib.unit_markers import marker_line_mismatch
from lib.util import norm_secnum


def done_keys(recs):
    """按文档顺序给每条单元记录分配身份键 ``(单元类型, 节点类型, 键, 同身份出现序号)``。

    🔴 必须带 ``ntype`` + 出现序号：条目编号在多数教材里**按编号家族各自重启**，
    同一章会出现单元类型与 ``key`` 全同、但节点类型不同的多个单元（``3.1-1`` 同时是
    Definition / Theorem / Lemma / Example）。旧版只用 ``(type, key)``，撞键即「整桶
    丢弃」，于是这些家族里**所有**已改好单元被静默打回 DRAFT——契约修正后重建 = 成批
    销毁 agent 劳动（Lehmann《Elements of Large-Sample Theory》ch3 实测：49 个 DONE
    只留住 29 个，其中 20 个正文源逐字节未变，纯属身份撞键误伤）。
    身份漂移不会误保旧稿：调用方还要求「旧记录 hash == 新渲染 hash」（正文源逐字节
    未变）才搬迁，对不上就保守回 DRAFT 重写。
    """
    cnt, out = {}, []
    for u in recs:
        base = (u.get("type"), u.get("ntype") or "", str(u.get("key")))
        occ = cnt.get(base, 0)
        cnt[base] = occ + 1
        out.append(base + (occ,))
    return out


def _match_keys(old_units, new_units):
    keys = done_keys(old_units)
    # 旧版清单没有 ntype。只有新旧两边的 (type, key) 均唯一、标题一致时，
    # 才能为本次匹配推断节点类型。计数包含 DRAFT，以免误认同号的另一条。
    # 推断身份后仍须核对原稿 hash。
    if new_units is not None and any("ntype" not in u for u in old_units):
        new_keys = done_keys(new_units)
        old_counts = Counter((t, key) for t, _, key, _ in keys)
        new_counts = Counter((t, key) for t, _, key, _ in new_keys)
        unique = {}
        for k, u in zip(new_keys, new_units):
            t, nt, key, _ = k
            if (nt and key.strip() and u.get("key") is not None
                    and old_counts[t, key] == new_counts[t, key] == 1):
                unique[t, key] = (k, u.get("name") or "")
        for i, (k, u) in enumerate(zip(keys, old_units)):
            match = unique.get((k[0], k[2]))
            if ("ntype" not in u and u.get("key") is not None and match
                    and (u.get("name") or "") == match[1]):
                keys[i] = match[0]
    return keys


def snapshot(folder):
    """只读清单和单元的原始字节，切换目录前再次核对，避免覆盖并发修改。"""
    folder = Path(folder)
    if not os.path.lexists(folder):
        return {}
    if folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
        raise RuntimeError(f"{folder} 是目录链接，拒绝替换")
    files = {}
    pending = [folder]
    while pending:
        for p in pending.pop().iterdir():
            if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
                raise RuntimeError(f"{p} 是链接，拒绝替换目录")
            name = p.relative_to(folder).as_posix()
            if p.is_file():
                files[name] = p.read_bytes()
            elif p.is_dir() and not (p.parent == folder and
                                      (name.lower().endswith(".md") or name.lower() == "manifest.json")):
                # 辅助目录（如 _dropped）只随章保存，不参与单元匹配。保留空目录。
                files[name + "/"] = None
                pending.append(p)
            else:
                raise RuntimeError(f"{p} 不是普通单元文件，拒绝替换目录")
    return files


def _is_unit(name):
    return "/" not in name and name.lower().endswith(".md")


def _read_old(folder, new_units):
    files = snapshot(folder)
    if not files:
        return files, {}, {}, set()
    try:
        old = json.loads(files["manifest.json"].decode("utf-8-sig"))
        units = old["units"]
        if not isinstance(units, list):
            raise ValueError("units 必须为列表")
        names = [u["file"] for u in units]
        ids = [str(u.get("id") or "") for u in units]
        if (len(set(map(os.path.normcase, names))) != len(names)
                or any(not name.endswith(".md") for name in names)
                or set(names) != {fn for fn in files if _is_unit(fn)}):
            raise ValueError("清单与实际单元文件不一致")
        if not all(ids) or len(set(ids)) != len(ids):
            raise ValueError("单元 id 缺失或重复")
        done = set()
        for u in units:
            if (u["type"] not in ("chapter", "section", "desc", "item", "exercise")
                    or "key" not in u or not isinstance(u.get("merge", True), bool)):
                raise ValueError(f"{u['file']} 类型、编号或 merge 开关无效")
            first = files[u["file"]].decode("utf-8-sig").split("\n", 1)[0].rstrip("\r")
            if mismatch := marker_line_mismatch(first, u, "源"):
                raise ValueError(f"{u['file']} {mismatch}，拒绝重建，请先核对文件与正文归属")
            if re.match(r"^<!--\s*book-summarizer\s+DONE\s+unit:", first):
                done.add(u["file"])
        keys = _match_keys(units, new_units)
        index = dict(zip(keys, units))
        if len(index) != len(units):
            raise ValueError("单元身份冲突")
        return files, old, index, done
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError(f"{folder} 无法安全重建已 DONE 单元，请先恢复清单和单元文件：{error}") from error


def _hash_error(u):
    h = u.get("hash")
    if not h:
        return "缺少原稿哈希"
    if not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{40}", h):
        return "原稿哈希格式错误"
    return ""


def load_done_index(folder, new_units=None):
    """只读索引不推测无哈希单元能否保留，完整判断由 plan_rebuild 执行。"""
    files, _, index, done = _read_old(folder, new_units)
    out = {}
    for k, u in index.items():
        if u["file"] not in done:
            continue
        if reason := _hash_error(u):
            raise RuntimeError(f"{u['file']} {reason}，拒绝重建")
        text = files[u["file"]].decode("utf-8-sig").replace("\r\n", "\n")
        out[k] = dict(u, _text=text)
    return out


def _ordinal(u):
    return norm_secnum(str(u.get("key") or "").strip()).casefold()


def _fingerprint(folder, before, after):
    # 确认只适用于该章、该次输入和该次输出，正文不写进报告。
    def digests(files):
        return {k: hashlib.sha256(v).hexdigest() if v is not None else None for k, v in files.items()}
    data = [str(Path(folder).resolve()), digests(before), digests(after)]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _keep_body(original, draft):
    # 如果首行没变，连 BOM、换行和尾随空格都不触碰。
    first, nl, body = original.partition(b"\n")
    mark = draft.partition(b"\n")[0].rstrip(b"\r").replace(b" DRAFT unit:", b" DONE unit:", 1)
    if first.decode("utf-8-sig").rstrip("\r") == mark.decode("utf-8"):
        return original
    end = b"\r" if first.endswith(b"\r") else b""
    return mark + end + nl + body


def plan_rebuild(folder, manifest, drafts, keep_done, contract_exercises):
    """把新渲染的清单和草稿转成最终写入内容。任何阻断项都会阻止整批写入。"""
    before, previous, old, done = _read_old(folder, manifest["units"])
    ch = manifest["chapter_key"]
    if str(previous.get("chapter_key", ch)) != ch:
        raise RuntimeError(f"{folder} 清单与章节编号不一致")
    if done and not keep_done:
        raise RuntimeError(f"{folder} 已有 DONE 单元，请使用 --force --keep-done")
    if keep_done:
        manifest = {**previous, **manifest, "final_md": previous.get("final_md", "")}
    new = dict(zip(done_keys(manifest["units"]), manifest["units"]))
    details, retained = [], []
    output = {n: data for n, data in before.items() if n != "manifest.json" and not _is_unit(n)}

    def note(action, u, reason="", target=None):
        row = {"action": action, "file": u["file"], "type": u["type"],
               "key": u["key"], "reason": reason, "merge": u.get("merge", True)}
        if target is not None:
            row.update(target=target["file"], old_hash=u.get("hash"), new_hash=target["hash"])
        details.append(row)

    # 只兼容独立保存在章末、明确排除拼接且新结构无对应节点的旧习题。
    # 遇到同号、重用文件名/id 或手拆的正文绝不猜测归属。
    old_ex = Counter(_ordinal(u) for u in old.values() if u["type"] == "exercise")
    new_ex = {_ordinal(u) for u in new.values() if u["type"] == "exercise"}
    new_ex.update(_ordinal(u) for u in contract_exercises)
    tail = set()
    for k, u in reversed(old.items()):
        if k in new or u["type"] != "exercise" or u.get("merge") is not False:
            break
        tail.add(k)

    # 旧书常有自定义文件名。身份序列未变时保留旧文件名和 id，避免译文失配。
    same_order = [k for k in old if k not in tail] == list(new)
    old_pos = {k: i for i, k in enumerate(old)}
    for i, (k, u) in enumerate(new.items()):
        prior = old.get(k)
        raw = drafts[u["file"]]
        if prior and "merge" in prior:
            u["merge"] = prior["merge"]
        if prior and keep_done and same_order:
            u["id"], u["file"] = prior["id"], prior["file"]
            raw = re.sub(rb"(?<=unit: id=)\S+", lambda _, uid=u["id"]: str(uid).encode(),
                         raw, count=1)
        if prior and prior["file"] in done:
            if prior.get("hash") == u["hash"]:
                # 保留人工备注等扩展字段，拆稿生成的字段以当前结构为准。
                for field, value in prior.items():
                    u.setdefault(field, value)
                raw = _keep_body(before[prior["file"]], raw)
                if (old_pos[k] != i or prior["id"] != u["id"] or prior["file"] != u["file"]
                        or (prior.get("name") or "") != u["name"]):
                    note("moved", prior, "顺序、标题、编号或文件名变化，请同步核对译文", u)
                else:
                    note("kept", prior, target=u)
        else:
            note("draft", u)
        output[u["file"]] = raw

    for k, u in old.items():
        is_done = u["file"] in done
        excluded = u.get("merge") is False
        if not is_done and not excluded:
            continue
        target = new.get(k)
        err = _hash_error(u) if is_done else ""
        if target is None and excluded:
            num = _ordinal(u)
            if u["type"] != "exercise":
                note("blocked", u, "排除的非习题单元缺少对应节点，请核对原有清单")
            elif not num or old_ex[num] != 1 or num in new_ex:
                note("blocked", u, "排除单元缺少唯一编号或与其他习题同号")
            elif is_done and k in tail and (not err or u.get("hash", "") in ("", None)):
                retained.append(u)
            else:
                note("blocked", u, "排除单元无法安全保留，请核对编号、位置和清单")
        elif err:
            note("blocked", u, err, target)
        elif target is None:
            note("removed", u, "新结构中没有对应单元")
        elif is_done and u["hash"] != target["hash"]:
            note("reset", u, "原稿哈希变化，已改稿将退回 DRAFT", target)

    ids = {str(u["id"]) for u in new.values()}
    names = {os.path.normcase(name) for name in output}
    for u in retained:
        if str(u["id"]) in ids or os.path.normcase(u["file"]) in names:
            note("blocked", u, "保留习题与重建单元的 id 或文件名冲突")
            continue
        note("excluded", u, "保留原文件和原记录，不补造哈希")
        manifest["units"].append(u)
        output[u["file"]] = before[u["file"]]
    output["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    counts = dict(Counter(row["action"] for row in details))
    blocked = bool(counts.get("blocked"))
    review = any(a in counts for a in ("removed", "reset", "moved"))
    report = {"chapter": ch, "counts": counts, "details": details,
              "status": "blocked" if blocked else "review" if review else "ready"}
    if review and not blocked:
        report["review_id"] = _fingerprint(folder, before, output)
    return before, output, report
