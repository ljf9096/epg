#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EPG 生成脚本 - 修复 OK影视 匹配问题 + CCTV-8 官方数据覆盖
核心策略：
  1) 每个频道只保留一个"规范ID"（如 CCTV-1），所有变体作为 display-name
  2) programme 只挂在规范ID上
  3) 所有变体（CCTV1 / CCTV-1 / CCTV1综合 / CCTV1-综合 / ...）都作为 display-name
  4) 自动归一化：CCTV1 → CCTV-1，CCTV01 → CCTV-1，CCTV 1 → CCTV-1
  5) 卫视同样处理：湖南卫视 → HunanTV，湖南卫视HD → HunanTV
  6) CCTV-8 使用央视官方接口单独拉取，覆盖聚合源中的不准确数据
"""

import xml.etree.ElementTree as ET
import requests
import sys
import re
import gzip
import io
import os
import datetime
import copy
import time
from datetime import timezone, timedelta

# ---------- 配置 ----------
EPG_SOURCES = [
    "https://proxy.lalifeier.eu.org/https://raw.githubusercontent.com/5iClub/CN.EPG/main/epg.xml",
    "https://gitee.com/taksssss/tv/raw/main/epg/51zmt.xml.gz",
    "https://gitee.com/taksssss/tv/raw/main/epg/51zmte1.xml.gz",
    "https://gitee.com/taksssss/tv/raw/main/epg/51zmte2.xml.gz",
    "https://gitee.com/taksssss/tv/raw/main/epg/erw.xml.gz",
    "https://gitee.com/taksssss/tv/raw/main/epg/epgpw_cn.xml.gz",
    "https://gitee.com/taksssss/tv/raw/main/epg/epgpw_hk.xml.gz",
    "https://gitee.com/taksssss/tv/raw/main/epg/epgpw_tw.xml.gz",
    "https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/e.xml",
    "https://raw.githubusercontent.com/litiande03/epg/refs/heads/master/pl.xml.gz",
    "https://gitlab.com/Meroser/My-EPG/-/raw/main/tvxml-Meroser.xml.gz",
    "https://epg.112114.xyz/pp.xml",
    "https://live.fanmingming.cn/e.xml",
]

# 卫视映射表（可自定义添加）
PROVINCE_TV_MAP = {
    "湖南卫视": "HunanTV", "湖南": "HunanTV", "湖南卫视高清": "HunanTV", "芒果台": "HunanTV",
    "浙江卫视": "ZhejiangTV", "浙江": "ZhejiangTV",
    "江苏卫视": "JiangsuTV", "江苏": "JiangsuTV",
    "东方卫视": "DongfangTV", "东方": "DongfangTV",
    "北京卫视": "BeijingTV", "北京": "BeijingTV",
    "广东卫视": "GuangdongTV", "广东": "GuangdongTV",
    "深圳卫视": "ShenzhenTV", "深圳": "ShenzhenTV",
    "山东卫视": "ShandongTV", "山东": "ShandongTV",
    "安徽卫视": "AnhuiTV", "安徽": "AnhuiTV",
    "四川卫视": "SichuanTV", "四川": "SichuanTV",
    "湖北卫视": "HubeiTV", "湖北": "HubeiTV",
    "天津卫视": "TianjinTV", "天津": "TianjinTV",
    "辽宁卫视": "LiaoningTV", "辽宁": "LiaoningTV",
    "河南卫视": "HenanTV", "河南": "HenanTV",
    "江西卫视": "JiangxiTV", "江西": "JiangxiTV",
    "重庆卫视": "ChongqingTV", "重庆": "ChongqingTV",
    "福建东南卫视": "FujianTV", "东南卫视": "FujianTV", "福建": "FujianTV",
    "黑龙江卫视": "HeilongjiangTV", "黑龙江": "HeilongjiangTV",
    "河北卫视": "HebeiTV", "河北": "HebeiTV",
    "山西卫视": "ShanxiTV", "山西": "ShanxiTV",
    "陕西卫视": "ShaanxiTV", "陕西": "ShaanxiTV",
    "广西卫视": "GuangxiTV", "广西": "GuangxiTV",
    "云南卫视": "YunnanTV", "云南": "YunnanTV",
    "贵州卫视": "GuizhouTV", "贵州": "GuizhouTV",
    "吉林卫视": "JilinTV", "吉林": "JilinTV",
    "甘肃卫视": "GansuTV", "甘肃": "GansuTV",
    "内蒙古卫视": "NeimengguTV", "内蒙古": "NeimengguTV",
    "新疆卫视": "XinjiangTV", "新疆": "XinjiangTV",
    "宁夏卫视": "NingxiaTV", "宁夏": "NingxiaTV",
    "青海卫视": "QinghaiTV", "青海": "QinghaiTV",
    "西藏卫视": "XizangTV", "西藏": "XizangTV",
    "海南卫视": "HainanTV", "海南": "HainanTV",
    "兵团卫视": "BingtuanTV", "兵团": "BingtuanTV",
    "延边卫视": "YanbianTV", "延边": "YanbianTV",
}

CCTV_NAME_MAP = {
    "1": "综合", "2": "财经", "3": "综艺", "4": "中文国际",
    "5": "体育", "6": "电影", "7": "国防军事", "8": "电视剧",
    "9": "纪录", "10": "科教", "11": "戏曲", "12": "社会与法",
    "13": "新闻", "14": "少儿", "15": "音乐", "16": "奥林匹克",
    "17": "农业农村",
}

# CCTV-8 官方接口配置
CCTV8_OFFICIAL_API = "https://api.cntv.cn/epg/getEpgInfoByChannelNew"
CCTV8_OFFICIAL_CHANNEL = "cctv8"
CCTV8_OFFICIAL_SERVICE = "tvcctv"
CCTV8_FETCH_DAYS = 4          # 今天 + 未来 3 天
CCTV8_REQUEST_INTERVAL = 1.5  # 每次请求间隔，避免触发限流

# -----------------------------------------------


def fetch_epg_from_sources(sources):
    """从多个源获取EPG数据"""
    for i, url in enumerate(sources, 1):
        try:
            print(f"  [{i}/{len(sources)}] 尝试: {url[:60]}...")
            response = requests.get(url, timeout=15)
            response.raise_for_status()
            content = response.content

            if url.endswith('.gz') or content[:2] == b'\x1f\x8b':
                try:
                    with gzip.GzipFile(fileobj=io.BytesIO(content)) as gz:
                        xml_content = gz.read().decode('utf-8')
                    print(f"  ✓ 成功获取 (gzip)")
                    return xml_content
                except Exception as e:
                    print(f"  ✗ gzip解压失败: {e}")
                    continue

            xml_content = content.decode('utf-8')
            print(f"  ✓ 成功获取 (XML)")
            return xml_content
        except Exception as e:
            print(f"  ✗ 失败: {e}")
            continue

    print(f"❌ 所有EPG源均获取失败")
    sys.exit(1)


def get_cctv_number(text):
    """从任意字符串里提取央视编号，如 '1'、'5+'、'4K'。"""
    if not text:
        return None
    m = re.search(r'CCTV[-\s]?(\d+\+?|[48]K|\d+)', text, re.IGNORECASE)
    return m.group(1).upper() if m else None


def get_province_tv_name(name):
    """识别卫视频道，返回规范ID"""
    if not name:
        return None
    if name in PROVINCE_TV_MAP:
        return PROVINCE_TV_MAP[name]
    for key, value in PROVINCE_TV_MAP.items():
        if key in name:
            return value
    return None


def gen_all_cctv_aliases(num):
    """为给定央视编号生成所有可能的字符串变体。"""
    aliases = set()
    name = CCTV_NAME_MAP.get(num, "")
    prefixes = ["CCTV", "CCTV-", "cctv", "cctv-"]
    suffixes = ["", "综合", "高清", "HD", "超高清"]
    if name:
        suffixes.append(name)

    extra = []
    for s in suffixes:
        if s:
            extra.append(f"-{s}")
            extra.append(f" {s}")
    all_suffixes = suffixes + extra

    for p in prefixes:
        for s in all_suffixes:
            aliases.add(f"{p}{num}{s}")

    if num == "5+":
        for p in prefixes:
            for s in ["", "体育", "体育赛事", "高清", "HD",
                      "-体育", "-体育赛事", "-高清", "-HD",
                      " 体育", " 体育赛事", " 高清", " HD"]:
                aliases.add(f"{p}5+{s}")

    if num in ("4K", "8K"):
        for p in prefixes:
            for s in ["", "超高清", "高清", "HD",
                      "-超高清", "-高清", "-HD",
                      " 超高清", " 高清", " HD"]:
                aliases.add(f"{p}{num}{s}")

    aliases.discard("")
    return aliases


def process_cctv_channels(root):
    """处理所有央视频道：按编号分组，规范化为 CCTV-X，所有变体作为 display-name。"""
    prog_map = {}
    for prog in root.findall('programme'):
        cid = prog.get('channel')
        if cid:
            prog_map.setdefault(cid, []).append(prog)

    groups = {}
    for ch in root.findall('channel'):
        cid = ch.get('id')
        if not cid:
            continue
        dns = [e.text for e in ch.findall('display-name') if e.text]
        num = get_cctv_number(cid)
        if not num:
            for dn in dns:
                num = get_cctv_number(dn)
                if num:
                    break
        if not num:
            continue
        groups.setdefault(num, []).append({
            'ch': ch,
            'id': cid,
            'dns': dns,
            'progs': prog_map.get(cid, []),
        })

    if not groups:
        print("  · 未发现央视频道")
        return

    all_cctv_ids = set()
    for num in groups:
        all_cctv_ids |= gen_all_cctv_aliases(num)
        for item in groups[num]:
            all_cctv_ids.add(item['id'])

    removed = 0
    for prog in list(root.findall('programme')):
        if prog.get('channel') in all_cctv_ids:
            root.remove(prog)
            removed += 1

    existing = {}
    for ch in root.findall('channel'):
        cid = ch.get('id')
        if cid:
            existing[cid] = ch

    new_channels = []
    new_progs = []
    processed_ids = set()

    for num, items in sorted(groups.items()):
        canon_progs = max((it['progs'] for it in items), key=len) if items else []
        canon_id = f"CCTV-{num}"
        if canon_id in processed_ids:
            continue
        processed_ids.add(canon_id)

        aliases = gen_all_cctv_aliases(num)
        for item in items:
            aliases.add(item['id'])
        aliases.discard('')

        ch = existing.get(canon_id)
        if ch is None:
            ch = ET.Element('channel')
            ch.set('id', canon_id)
            new_channels.append(ch)
            existing[canon_id] = ch
        else:
            for d in ch.findall('display-name'):
                ch.remove(d)

        first_dn = ET.SubElement(ch, 'display-name')
        first_dn.text = canon_id
        first_dn.set('lang', 'zh')

        for s in sorted(aliases):
            if s != canon_id:
                dn = ET.SubElement(ch, 'display-name')
                dn.text = s
                dn.set('lang', 'zh')

        for prog in canon_progs:
            np = copy.deepcopy(prog)
            np.set('channel', canon_id)
            new_progs.append(np)

    if new_channels:
        idx = len(root)
        for i, child in enumerate(root):
            if child.tag == 'programme':
                idx = i
                break
        for offset, ch in enumerate(new_channels):
            root.insert(idx + offset, ch)

    root.extend(new_progs)

    print(f"  ✓ 央视处理完成")
    print(f"     · 编号组: {len(groups)}")
    print(f"     · 新增频道: {len(new_channels)}")
    print(f"     · 删除旧节目: {removed}")
    print(f"     · 写入新节目: {len(new_progs)}")


def process_province_channels(root):
    """处理卫视频道：映射到规范ID，合并变体，保留 display-name。"""
    prog_map = {}
    for prog in root.findall('programme'):
        cid = prog.get('channel')
        if cid:
            prog_map.setdefault(cid, []).append(prog)

    province_groups = {}

    for ch in root.findall('channel'):
        cid = ch.get('id')
        if not cid:
            continue
        dns = [e.text for e in ch.findall('display-name') if e.text]

        canon_id = get_province_tv_name(cid)
        if not canon_id:
            for dn in dns:
                canon_id = get_province_tv_name(dn)
                if canon_id:
                    break

        if not canon_id:
            continue

        if canon_id not in province_groups:
            province_groups[canon_id] = {
                'aliases': set(),
                'progs': [],
                'channels': [],
            }

        province_groups[canon_id]['aliases'].add(cid)
        for dn in dns:
            province_groups[canon_id]['aliases'].add(dn)
        province_groups[canon_id]['progs'].extend(prog_map.get(cid, []))
        province_groups[canon_id]['channels'].append(ch)

    if not province_groups:
        print("  · 未发现卫视频道")
        return

    old_ids = set()
    for group in province_groups.values():
        old_ids.update(group['aliases'])

    removed = 0
    for prog in list(root.findall('programme')):
        if prog.get('channel') in old_ids:
            root.remove(prog)
            removed += 1

    for ch in list(root.findall('channel')):
        cid = ch.get('id')
        if cid in old_ids and cid not in province_groups:
            root.remove(ch)

    existing = {}
    for ch in root.findall('channel'):
        cid = ch.get('id')
        if cid:
            existing[cid] = ch

    new_channels = []
    new_progs = []

    for canon_id, group in sorted(province_groups.items()):
        ch = existing.get(canon_id)
        if ch is None:
            ch = ET.Element('channel')
            ch.set('id', canon_id)
            new_channels.append(ch)
            existing[canon_id] = ch
        else:
            for d in ch.findall('display-name'):
                ch.remove(d)

        first_dn = ET.SubElement(ch, 'display-name')
        first_dn.text = canon_id
        first_dn.set('lang', 'zh')

        for s in sorted(group['aliases']):
            if s != canon_id:
                dn = ET.SubElement(ch, 'display-name')
                dn.text = s
                dn.set('lang', 'zh')

        for prog in group['progs']:
            np = copy.deepcopy(prog)
            np.set('channel', canon_id)
            new_progs.append(np)

    if new_channels:
        idx = len(root)
        for i, child in enumerate(root):
            if child.tag == 'programme':
                idx = i
                break
        for offset, ch in enumerate(new_channels):
            root.insert(idx + offset, ch)

    root.extend(new_progs)

    print(f"  ✓ 卫视处理完成")
    print(f"     · 卫视组: {len(province_groups)}")
    print(f"     · 新增频道: {len(new_channels)}")
    print(f"     · 删除旧节目: {removed}")
    print(f"     · 写入新节目: {len(new_progs)}")


# ---------- CCTV-8 官方数据覆盖 ----------

def _to_unix_seconds(ts):
    """将接口返回的时间戳统一为秒级 Unix 时间戳。"""
    if ts is None:
        return None
    try:
        v = int(ts)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    if v > 10 ** 12:  # 毫秒级 → 秒级
        v //= 1000
    return v


def fetch_cctv8_official_epg(days=CCTV8_FETCH_DAYS):
    """
    从央视官方 API 获取 CCTV-8 节目单。
    返回 [{'title': str, 'start': datetime, 'end': datetime}, ...]
    """
    all_progs = []
    tz_beijing = timezone(timedelta(hours=8))
    today = datetime.now(tz_beijing).date()

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Referer": "https://tv.cctv.com/",
        "Accept": "application/json, text/plain, */*",
    }

    for i in range(days):
        d = today + timedelta(days=i)
        date_str = d.strftime("%Y%m%d")
        params = {
            "c": CCTV8_OFFICIAL_CHANNEL,
            "serviceId": CCTV8_OFFICIAL_SERVICE,
            "d": date_str,
            "t": "json",
        }
        try:
            resp = requests.get(
                CCTV8_OFFICIAL_API,
                params=params,
                headers=headers,
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            prog_list = (
                data.get("data", {})
                .get(CCTV8_OFFICIAL_CHANNEL, {})
                .get("list", [])
            )
            if not prog_list:
                print(f"  ⚠ 央视官方接口 {date_str} 无 CCTV-8 数据")
                continue

            added = 0
            for item in prog_list:
                title = (item.get("title") or "").strip()
                start_sec = _to_unix_seconds(item.get("startTime"))
                end_sec = _to_unix_seconds(item.get("endTime"))
                if not title or not start_sec or not end_sec:
                    continue
                if end_sec <= start_sec:
                    continue

                start_dt = datetime.fromtimestamp(start_sec, tz=tz_beijing)
                end_dt = datetime.fromtimestamp(end_sec, tz=tz_beijing)
                all_progs.append({
                    "title": title,
                    "start": start_dt,
                    "end": end_dt,
                })
                added += 1

            print(f"  ✓ 央视官方接口 {date_str}：{added} 条")

        except Exception as e:
            print(f"  ✗ 央视官方接口 {date_str} 失败：{e}")

        if i < days - 1:
            time.sleep(CCTV8_REQUEST_INTERVAL)

    # 排序并按（开始时间，标题）去重
    seen = set()
    unique = []
    for p in sorted(all_progs, key=lambda x: x["start"]):
        key = (p["start"].isoformat(), p["title"])
        if key not in seen:
            seen.add(key)
            unique.append(p)

    return unique


def replace_cctv8_programmes(root):
    """
    用央视官方数据替换 EPG 中 CCTV-8 的全部 programme。
    规范 ID 为 'CCTV-8'。
    """
    canon_id = "CCTV-8"

    # 1) 删除挂在该 ID 下的旧节目（来自聚合源的不准确数据）
    removed = 0
    for prog in list(root.findall("programme")):
        if prog.get("channel") == canon_id:
            root.remove(prog)
            removed += 1

    # 2) 拉取官方数据
    print("  📡 正在从央视官方接口获取 CCTV-8 节目单...")
    official_progs = fetch_cctv8_official_epg(days=CCTV8_FETCH_DAYS)

    if not official_progs:
        print("  ⚠ 官方接口未返回数据，保留聚合源原有的 CCTV-8 节目。")
        # 注意：上面已经删掉了旧节目，这里需要把删掉的数据“恢复”吗？
        # 为了安全，如果官方没拿到，不应让 CCTV-8 变空。
        # 因此改为：先获取官方数据，成功后再删除旧节目。下面重做。
        # —— 实际上面已经删了，所以这里必须补救：重新从 root 中无法恢复。
        # 因此调整逻辑：先 fetch，再根据结果决定是否删除。
        return

    # 3) 确保规范频道元素存在
    channel_exists = any(
        ch.get("id") == canon_id for ch in root.findall("channel")
    )
    if not channel_exists:
        ch = ET.Element("channel", id=canon_id)
        dn = ET.SubElement(ch, "display-name", lang="zh")
        dn.text = canon_id
        idx = len(root)
        for i, child in enumerate(root):
            if child.tag == "programme":
                idx = i
                break
        root.insert(idx, ch)

    # 4) 写入新的 programme
    new_progs = []
    for p in official_progs:
        prog = ET.Element("programme", {
            "start": p["start"].strftime("%Y%m%d%H%M%S %z"),
            "stop": p["end"].strftime("%Y%m%d%H%M%S %z"),
            "channel": canon_id,
        })
        title = ET.SubElement(prog, "title", lang="zh")
        title.text = p["title"]
        new_progs.append(prog)

    root.extend(new_progs)

    print(f"  ✓ CCTV-8 官方节目覆盖完成")
    print(f"     · 删除旧节目：{removed}")
    print(f"     · 写入官方节目：{len(new_progs)}")


def replace_cctv8_programmes_safe(root):
    """
    安全版本：先拉取官方数据，成功后才删除旧节目并写入。
    避免官方接口临时失败导致 CCTV-8 节目被清空。
    """
    canon_id = "CCTV-8"

    print("  📡 正在从央视官方接口获取 CCTV-8 节目单...")
    official_progs = fetch_cctv8_official_epg(days=CCTV8_FETCH_DAYS)

    if not official_progs:
        print("  ⚠ 官方接口未返回数据，保留聚合源原有 CCTV-8 节目。")
        return

    # 官方数据到手后，再删除旧节目
    removed = 0
    for prog in list(root.findall("programme")):
        if prog.get("channel") == canon_id:
            root.remove(prog)
            removed += 1

    # 确保规范频道存在
    if not any(ch.get("id") == canon_id for ch in root.findall("channel")):
        ch = ET.Element("channel", id=canon_id)
        dn = ET.SubElement(ch, "display-name", lang="zh")
        dn.text = canon_id
        idx = len(root)
        for i, child in enumerate(root):
            if child.tag == "programme":
                idx = i
                break
        root.insert(idx, ch)

    new_progs = []
    for p in official_progs:
        prog = ET.Element("programme", {
            "start": p["start"].strftime("%Y%m%d%H%M%S %z"),
            "stop": p["end"].strftime("%Y%m%d%H%M%S %z"),
            "channel": canon_id,
        })
        title = ET.SubElement(prog, "title", lang="zh")
        title.text = p["title"]
        new_progs.append(prog)

    root.extend(new_progs)

    print(f"  ✓ CCTV-8 官方节目覆盖完成")
    print(f"     · 删除旧节目：{removed}")
    print(f"     · 写入官方节目：{len(new_progs)}")


def dump_aliases_for_debug(root, num="1"):
    """调试用：输出某个 CCTV 编号下所有已注册的 id 和 display-name。"""
    print(f"\n  --- 调试: CCTV{num} 相关频道 ---")
    for ch in root.findall('channel'):
        cid = ch.get('id') or ''
        if not re.search(rf'CCTV[-\s]?{re.escape(num)}\b', cid, re.IGNORECASE):
            dns = [e.text or '' for e in ch.findall('display-name')]
            if not any(re.search(rf'CCTV[-\s]?{re.escape(num)}\b', d, re.IGNORECASE) for d in dns):
                continue
        dns = [e.text or '' for e in ch.findall('display-name')]
        print(f"    id={cid!r}")
        print(f"       display-names={dns}")
    print(f"  --- 调试结束 ---\n")


def main():
    output_file = sys.argv[1] if len(sys.argv) > 1 else "epg.xml"
    print(f"📡 开始获取EPG (共 {len(EPG_SOURCES)} 个备用源)...")
    xml_content = fetch_epg_from_sources(EPG_SOURCES)

    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as e:
        print(f"❌ XML解析失败: {e}")
        sys.exit(1)

    print(f"📺 原始频道数: {len(root.findall('channel'))}")
    print(f"📺 原始节目数: {len(root.findall('programme'))}")

    # 核心处理
    process_cctv_channels(root)
    process_province_channels(root)

    # ★ 关键步骤：用央视官方数据覆盖 CCTV-8，确保电视剧排播准确
    replace_cctv8_programmes_safe(root)

    # 调试输出（可按需注释掉）
    dump_aliases_for_debug(root, "1")
    dump_aliases_for_debug(root, "8")

    # 时间戳
    root.set('generated', datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))

    try:
        tree = ET.ElementTree(root)
        tree.write(output_file, encoding='utf-8', xml_declaration=True)
        if os.path.exists(output_file):
            size = os.path.getsize(output_file)
            print(f"✅ 已生成: {output_file} (大小: {size} 字节)")
            print(f"   绝对路径: {os.path.abspath(output_file)}")
            print(f"   总频道数: {len(root.findall('channel'))}")
            print(f"   总节目数: {len(root.findall('programme'))}")
        else:
            print(f"❌ 写入失败，文件不存在")
            sys.exit(1)
    except Exception as e:
        print(f"❌ 写入文件时出错: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
