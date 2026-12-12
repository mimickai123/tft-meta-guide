import json
import os
import re
from datetime import datetime, timezone
import requests
from playwright.sync_api import sync_playwright

OUTPUT_PATH = "data/meta.json"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/134.0.0.0 Safari/537.36"
    )
}

BASE_COMPONENTS = {
    "b.f. sword": ("sword", "暴風大劍"),
    "recurve bow": ("bow", "反曲弓"),
    "needlessly large rod": ("rod", "巨型魔棒"),
    "tear of the goddess": ("tear", "女神之淚"),
    "chain vest": ("vest", "鎖子甲"),
    "negatron cloak": ("cloak", "負極斗篷"),
    "giant's belt": ("belt", "巨人腰帶"),
    "sparring gloves": ("glove", "格鬥手套"),
    "spatula": ("spatula", "鍋鏟"),
    "frying pan": ("pan", "平底鍋"),
}


def norm_key(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def get_json(url, timeout=25):
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r.json()


def load_set19_lookups():
    """載入 Set 19 繁中／英文雙語辭典（英雄、羈絆、裝備配方、轉職、海克斯）"""
    zh_data = get_json("https://data.metatft.com/lookups/TFTSet19_latest_zh_tw.json")
    en_data = get_json("https://data.metatft.com/lookups/TFTSet19_latest_en_us.json")

    en_units = {u.get("apiName"): u for u in en_data.get("units", []) if u.get("apiName")}
    en_traits = {t.get("apiName"): t for t in en_data.get("traits", []) if t.get("apiName")}
    en_items = {i.get("apiName"): i for i in en_data.get("items", []) if i.get("apiName")}

    units = {}
    en_unit_to_api = {}
    for u in zh_data.get("units", []):
        api = u.get("apiName")
        if not api:
            continue
        en_name = (en_units.get(api, {}).get("name") or u.get("en_name") or api).strip()
        zh_name = (u.get("name") or en_name).strip()
        cost = u.get("cost") or 0
        traits = u.get("traitApiNames") or []
        units[api] = {
            "apiName": api,
            "name": zh_name,
            "enName": en_name,
            "cost": cost,
            "traits": traits,
        }
        if cost and cost > 0:
            en_unit_to_api[norm_key(en_name)] = api
            en_unit_to_api[norm_key(zh_name)] = api

    traits = {}
    for t in zh_data.get("traits", []):
        api = t.get("apiName")
        if not api:
            continue
        en_name = (t.get("en_name") or en_traits.get(api, {}).get("name") or api).strip()
        zh_name = (t.get("name") or en_name).strip()
        traits[api] = {"apiName": api, "name": zh_name, "enName": en_name}

    items = {}
    components = []
    comp_api_to_short = {}
    for i in zh_data.get("items", []):
        api = i.get("apiName")
        if not api:
            continue
        en_name = (i.get("en_name") or en_items.get(api, {}).get("name") or api).strip()
        zh_name = (i.get("name") or en_name).strip()
        composition = i.get("composition") or []
        lower_en = en_name.lower()
        is_comp = (lower_en in BASE_COMPONENTS) and ("Component" in api or not composition)
        is_emblem = ("emblem" in api.lower()) or ("emblem" in lower_en) or ("紋章" in zh_name) or ("轉職" in zh_name)

        short_id = BASE_COMPONENTS[lower_en][0] if lower_en in BASE_COMPONENTS else None
        if is_comp and short_id and api not in comp_api_to_short:
            comp_api_to_short[api] = short_id
            components.append({
                "id": short_id,
                "apiName": api,
                "name": zh_name,
                "enName": en_name,
            })

        items[api] = {
            "apiName": api,
            "name": zh_name,
            "enName": en_name,
            "composition": composition,
            "isComponent": is_comp,
            "shortId": short_id,
            "isEmblem": is_emblem,
            "associatedTraits": i.get("associatedTraits") or [],
        }

    # 整理裝備合成配方與轉職清單
    recipes = []
    emblems = []
    for api, info in items.items():
        comp_shorts = [comp_api_to_short.get(c) for c in info["composition"] if c in comp_api_to_short]
        if len(comp_shorts) == 2:
            recipes.append({
                "apiName": api,
                "name": info["name"],
                "enName": info["enName"],
                "components": comp_shorts,
                "isEmblem": info["isEmblem"],
                "associatedTraits": info["associatedTraits"],
            })
        if info["isEmblem"]:
            emblems.append({
                "apiName": api,
                "name": info["name"],
                "enName": info["enName"],
                "craftable": len(comp_shorts) == 2,
                "components": comp_shorts,
                "associatedTraits": info["associatedTraits"],
            })

    # 整理 Set 19 海克斯與方向分類（econ / items / combat / emblem）
    augments = []
    for a in zh_data.get("augments", []):
        api = a.get("apiName")
        name = a.get("name")
        if not api or not name:
            continue
        rarity = (a.get("rarity") or "Gold").lower()
        if rarity not in ("silver", "gold", "prismatic"):
            rarity = "gold"
        tags_blob = " ".join((a.get("tags") or []) + (a.get("manual_tags") or [])).lower()
        desc = re.sub(r"<[^>]+>", "", a.get("desc") or "").strip()

        if "emblem" in tags_blob or "crest" in api.lower() or "crown" in api.lower() or "紋章" in name:
            cat = "emblem"
        elif "econ" in tags_blob or "economic" in tags_blob or "gold" in tags_blob:
            cat = "econ"
        elif "item" in tags_blob or "component" in tags_blob:
            cat = "items"
        else:
            cat = "combat"

        augments.append({
            "apiName": api,
            "name": name,
            "enName": a.get("en_name") or api,
            "desc": desc[:180],
            "rarity": rarity,
            "rounds": a.get("rounds") or ["2-1", "3-2", "4-2"],
            "category": cat,
            "associatedTraits": a.get("associatedTraits") or [],
        })

    return {
        "units": units,
        "en_unit_to_api": en_unit_to_api,
        "traits": traits,
        "items": items,
        "components": components,
        "comp_api_to_short": comp_api_to_short,
        "recipes": recipes,
        "emblems": emblems,
        "augments": augments,
    }


def fetch_metatft_comps(lookups):
    """直接讀取 MetaTFT 公開統計 API，計算真實 19.1c 勝率、吃分率與核心裝備"""
    patch_info = get_json("https://api-hc.metatft.com/tft-stat-api/patch")
    patch_str = f"{patch_info.get('patch', '19.1')}{patch_info.get('b_patch_version', '')}"

    stats_url = (
        "https://api-hc.metatft.com/tft-comps-api/comps_stats"
        "?queue=1100&patch=current&days=3"
        "&rank=CHALLENGER,DIAMOND,EMERALD,GRANDMASTER,MASTER,PLATINUM"
        "&permit_filter_adjustment=true"
    )
    stats_json = get_json(stats_url)
    data_json = get_json("https://api-hc.metatft.com/tft-comps-api/comps_data?queue=1100")
    unit_items_json = get_json("https://api-hc.metatft.com/tft-comps-api/unit_items_processed")

    cluster_details = data_json.get("results", {}).get("data", {}).get("cluster_details", {})
    unit_items_map = unit_items_json.get("units", {})

    total_boards = 0
    stats_rows = []
    for row in stats_json.get("results", []):
        cid = str(row.get("cluster", ""))
        places = row.get("places", [])
        if cid == "" and places:
            total_boards = places[0]
        elif cid and len(places) >= 8:
            stats_rows.append((cid, places, row.get("count") or sum(places[:8])))

    lobbies = max(total_boards / 8.0, 1.0)
    comps = []

    for cid, places, count in stats_rows:
        detail = cluster_details.get(cid)
        if not detail or count < 1000:
            continue

        total = sum(places[:8])
        if total <= 0:
            continue

        avg_place = round(sum((idx + 1) * p for idx, p in enumerate(places[:8])) / total, 2)
        win_rate = round(places[0] / total * 100, 1)
        top4_rate = round(sum(places[:4]) / total * 100, 1)
        pick_rate = round(total / lobbies, 2)

        # 陣容名稱（中／英）
        name_parts_zh = []
        name_parts_en = []
        for part in detail.get("name", []):
            p_api = part.get("name", "")
            if part.get("type") == "trait" and p_api in lookups["traits"]:
                name_parts_zh.append(lookups["traits"][p_api]["name"])
                name_parts_en.append(lookups["traits"][p_api]["enName"])
            elif p_api in lookups["units"]:
                name_parts_zh.append(lookups["units"][p_api]["name"])
                name_parts_en.append(lookups["units"][p_api]["enName"])
        zh_title = " ".join(name_parts_zh) if name_parts_zh else f"陣容 {cid}"
        en_title = " ".join(name_parts_en) if name_parts_en else zh_title

        # 解析陣容棋子與核心裝備
        unit_apis = [u.strip() for u in (detail.get("units_string") or "").split(",") if u.strip()]
        builds_by_unit = {}
        for b in detail.get("builds", []):
            u_api = b.get("unit")
            b_items = b.get("buildName") or []
            if u_api and b_items and u_api not in builds_by_unit:
                builds_by_unit[u_api] = b_items[:3]

        # 標記是否為賭狗（三星）或速八
        stars = detail.get("stars") or []
        star_apis = set()
        for s in stars:
            if isinstance(s, str):
                star_apis.add(s)
            elif isinstance(s, dict) and s.get("unit"):
                star_apis.add(s["unit"])

        comp_units = []
        core_items_map = {}
        req_components = {}
        emblems_map = {}

        for u_api in unit_apis:
            u_info = lookups["units"].get(u_api, {"apiName": u_api, "name": u_api, "enName": u_api, "cost": 1})
            raw_items = builds_by_unit.get(u_api, [])
            is_carry = u_api in builds_by_unit

            # 若核心裝備少於 3 件，從 unit_items_processed 補推薦裝備供參考（不強制計入必備散件）
            if not raw_items and u_api in unit_items_map and len(comp_units) < 2:
                raw_items = [x["itemName"] for x in unit_items_map[u_api].get("items", [])[:3] if x.get("itemName")]

            unit_item_objs = []
            for it_api in raw_items:
                it_info = lookups["items"].get(it_api)
                if not it_info:
                    continue
                comp_shorts = [
                    lookups["comp_api_to_short"][c]
                    for c in it_info["composition"]
                    if c in lookups["comp_api_to_short"]
                ]
                item_obj = {
                    "apiName": it_api,
                    "name": it_info["name"],
                    "enName": it_info["enName"],
                    "components": comp_shorts,
                    "isEmblem": it_info["isEmblem"],
                }
                unit_item_objs.append(item_obj)
                if is_carry:
                    core_items_map[it_api] = item_obj
                    for cs in comp_shorts:
                        req_components[cs] = req_components.get(cs, 0) + 1
                    if it_info["isEmblem"]:
                        emblems_map[it_api] = {"apiName": it_api, "name": it_info["name"], "enName": it_info["enName"]}

            comp_units.append({
                "apiName": u_api,
                "name": u_info["name"],
                "enName": u_info["enName"],
                "cost": u_info["cost"],
                "isCarry": is_carry,
                "threeStar": u_api in star_apis,
                "items": unit_item_objs,
            })

        # 依主 C 與費用排序棋子
        comp_units.sort(key=lambda x: (not x["isCarry"], -x["cost"], x["name"]))

        # 解析啟動羈絆
        comp_traits = []
        for t_raw in (detail.get("traits_string") or "").split(","):
            t_raw = t_raw.strip()
            if not t_raw:
                continue
            parts = t_raw.rsplit("_", 1)
            t_api = parts[0]
            t_tier = int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else 1
            t_info = lookups["traits"].get(t_api, {"name": t_api, "enName": t_api})
            comp_traits.append({
                "apiName": t_api,
                "name": t_info["name"],
                "enName": t_info["enName"],
                "tier": t_tier,
            })
        comp_traits.sort(key=lambda x: -x["tier"])

        # 基礎分級
        if avg_place <= 4.25:
            tier = "S"
        elif avg_place <= 4.45:
            tier = "A"
        elif avg_place <= 4.65:
            tier = "B"
        else:
            tier = "C"

        playstyle = "賭狗陣容" if star_apis else "速 8 營運"

        comps.append({
            "id": f"comp_{cid}",
            "clusterId": cid,
            "name": zh_title,
            "enName": en_title,
            "tier": tier,
            "playstyle": playstyle,
            "stats": {
                "avgPlace": avg_place,
                "top4Rate": top4_rate,
                "winRate": win_rate,
                "pickRate": pick_rate,
                "games": total,
            },
            "platformStats": {
                "metatft": {
                    "tier": tier,
                    "avgPlace": avg_place,
                    "top4Rate": top4_rate,
                    "winRate": win_rate,
                    "pickRate": pick_rate,
                    "games": total,
                },
                "opgg": None,
                "tftacademy": None,
            },
            "unitApiSet": set(unit_apis),
            "units": comp_units,
            "traits": comp_traits,
            "coreItems": list(core_items_map.values()),
            "requiredComponents": req_components,
            "emblems": list(emblems_map.values()),
