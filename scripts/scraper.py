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
        })

    # 依平均名次排序取前 30 套主流陣容
    comps.sort(key=lambda c: c["stats"]["avgPlace"])
    return patch_str, total_boards, comps[:30]


def fetch_tftacademy_unlocks(lookups):
    """抓取 TFT Academy Set 19 英雄解鎖圖鑑並轉成繁中英雄名"""
    unlocks_out = []
    try:
        champs_json = get_json("https://tftacademy.com/api/assets/champions?set=19")
        unlocks_json = get_json("https://tftacademy.com/api/assets/unlocks?set=19")

        id_to_champ = {c["id"]: c for c in champs_json.get("champions", []) if c.get("id")}
        for u in unlocks_json.get("unlocks", []):
            c_obj = id_to_champ.get(u.get("champion"))
            if not c_obj:
                continue
            api = c_obj.get("apiName", "")
            zh_u = lookups["units"].get(api, {})
            unlocks_out.append({
                "unitApi": api,
                "unitName": zh_u.get("name") or c_obj.get("name", ""),
                "enName": c_obj.get("name", ""),
                "cost": zh_u.get("cost") or c_obj.get("cost", 1),
                "condition": (u.get("description") or "").strip(),
            })
        unlocks_out.sort(key=lambda x: (-x["cost"], x["unitName"]))
    except Exception as e:
        print(f"[WARN] TFT Academy 解鎖圖鑑抓取失敗: {e}")
    return unlocks_out


def setup_fast_routes(page):
    """攔截圖片、字體與廣告請求，大幅加速 Playwright 抓取速度"""
    blocked_domains = (
        "doubleclick.net", "criteo.com", "nitropay.com", "gumgum.com",
        "adnxs.com", "rubiconproject.com", "id5-sync.com", "vidcrunch.com",
        "avplayer.com", "sparteo.com", "3lift.com", "btloader.com",
        "crwdcntrl.net", "adsrvr.org", "privacymanager.io", "vdo.ai",
    )

    def handle_route(route):
        req = route.request
        if req.resource_type in ("image", "media", "font"):
            return route.abort()
        url_l = req.url.lower()
        if any(d in url_l for d in blocked_domains):
            return route.abort()
        return route.continue_()

    page.route("**/*", handle_route)


def scrape_tftacademy_comps(page, lookups):
    """爬取 TFT Academy 榜單與單一陣容內頁的海克斯方向優先級、分級與階段運營指南"""
    guides = []
    priority_map = {
        "econ": "econ",
        "economy": "econ",
        "items": "items",
        "item": "items",
        "combat": "combat",
        "emblem": "emblem",
        "emblems": "emblem",
        "trait": "emblem",
        "traits": "emblem",
    }

    try:
        page.goto("https://tftacademy.com/tierlist/comps", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(4500)
        links = page.evaluate("""() => {
            const seen = new Set();
            const out = [];
            for (const a of document.querySelectorAll('a[href*="/tierlist/comps/set-19"]')) {
                if (!seen.has(a.href)) {
                    seen.add(a.href);
                    out.push(a.href);
                }
            }
            return out.slice(0, 26);
        }""")
        print(f"[INFO] TFT Academy 發現 {len(links)} 套陣容內頁")

        for url in links:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(2200)

                page_info = page.evaluate("""() => {
                    let ldTitle = '';
                    let ldDesc = '';
                    for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
                        try {
                            const j = JSON.parse(s.textContent);
                            const main = j.mainEntity || j;
                            if (main.headline) ldTitle = main.headline;
                            if (main.description) ldDesc = main.description;
                        } catch {}
                    }
                    return {
                        ldTitle,
                        ldDesc,
                        text: document.body ? document.body.innerText : ''
                    };
                }""")

                lines = [ln.strip() for ln in page_info["text"].splitlines() if ln.strip()]
                if "Augments" not in lines:
                    continue

                aug_idx = lines.index("Augments")

                # 解析海克斯方向優先級（Augments 之後連續出現的 Econ / Items / Combat / Emblem）
                aug_priority = []
                for ln in lines[aug_idx + 1: aug_idx + 10]:
                    key = ln.lower().strip()
                    if key in priority_map:
                        val = priority_map[key]
                        if val not in aug_priority:
                            aug_priority.append(val)
                    elif aug_priority:
                        break

                # 解析 Tier、Title、Playstyle（在 Augments 上方）
                tier = "A"
                playstyle = ""
                title = page_info["ldTitle"] or url.rsplit("/", 1)[-1]
                for ln in reversed(lines[max(0, aug_idx - 15): aug_idx]):
                    if re.search(r"(FAST|REROLL|FLEX|COST|LEVEL|EASY|MEDIUM|HARD)", ln, re.I) and not playstyle:
                        playstyle = ln
                    elif ln in ("S", "A", "B", "C", "X"):
                        tier = ln
                        break

                # 提取該陣容內的棋子（Augments 到 Early Units / Positioning Example 之間）
                end_idx = len(lines)
                for stop_word in ("Early Units", "Positioning Example", "General Tips"):
                    if stop_word in lines[aug_idx:]:
                        end_idx = min(end_idx, lines.index(stop_word, aug_idx))
                unit_apis = set()
                for ln in lines[aug_idx:end_idx]:
                    nk = norm_key(ln)
                    if nk in lookups["en_unit_to_api"]:
                        unit_apis.add(lookups["en_unit_to_api"][nk])

                # 提取階段運營建議
                def extract_section(header_name):
                    if header_name in lines:
                        idx = lines.index(header_name)
                        if idx + 1 < len(lines):
                            return lines[idx + 1][:320]
                    return ""

                tips = {
                    "general": extract_section("General Tips") or page_info["ldDesc"][:320],
                    "stage2": extract_section("Stage 2"),
                    "stage3": extract_section("Stage 3"),
                    "stage4": extract_section("Stage 4"),
                }

                guides.append({
                    "url": url,
                    "title": title,
                    "tier": tier,
                    "playstyle": playstyle,
                    "augmentPriority": aug_priority,
                    "unitApiSet": unit_apis,
                    "tips": tips,
                })
            except Exception as e:
                print(f"[WARN] TFT Academy 單頁解析跳過 ({url}): {e}")
    except Exception as e:
        print(f"[WARN] TFT Academy 列表抓取失敗: {e}")

    return guides


def scrape_opgg_comps(page, lookups):
    """爬取 OP.GG TFT 陣容統計榜單並配對棋子 API 名稱"""
    opgg_comps = []
    try:
        page.goto("https://tft.op.gg/meta-trends/comps", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(5000)
        for y in (1200, 2600, 4200):
            page.evaluate(f"window.scrollTo(0, {y})")
            page.wait_for_timeout(800)

        raw_text = page.evaluate("() => document.body ? document.body.innerText : ''")
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

        for i, ln in enumerate(lines):
            if ln != "Avg. place":
                continue
            try:
                avg_place = float(lines[i + 1])
                pick_rate = float(lines[i + 3]) if lines[i + 2] == "Pick rate" else 0.0
                win_rate = float(lines[i + 5].replace("%", "")) if lines[i + 4] == "Win rate" else 0.0
                top4_rate = float(lines[i + 7].replace("%", "")) if lines[i + 6] == "Top 4 rate" else 0.0
                games = int(lines[i + 9].replace(",", "")) if i + 9 < len(lines) and lines[i + 8] == "Games" else 0

                # 往回掃描最多 28 行抓出該卡片的棋子與名稱
                window = lines[max(0, i - 28): i]
                unit_apis = set()
                comp_name = ""
                for w in window:
                    nk = norm_key(w)
                    if nk in lookups["en_unit_to_api"]:
                        unit_apis.add(lookups["en_unit_to_api"][nk])

                for idx_w, w in enumerate(window):
                    if re.search(r"(Reroll|Fast leveling|Slow roll|Standard)", w, re.I) and idx_w > 0:
                        comp_name = window[idx_w - 1]
                        break

                if len(unit_apis) >= 3:
                    opgg_comps.append({
                        "name": comp_name,
                        "avgPlace": round(avg_place, 2),
                        "pickRate": round(pick_rate, 2),
                        "winRate": round(win_rate, 1),
                        "top4Rate": round(top4_rate, 1),
                        "games": games,
                        "unitApiSet": unit_apis,
                    })
            except Exception:
                continue
    except Exception as e:
        print(f"[WARN] OP.GG 抓取失敗: {e}")

    print(f"[INFO] OP.GG 成功解析 {len(opgg_comps)} 套陣容")
    return opgg_comps


def best_match(target_units, candidates, min_jaccard=0.38):
    """以陣容棋子集合重疊度（Jaccard）配對跨網站同一套陣容"""
    best_item = None
    best_score = 0.0
    for c in candidates:
        c_units = c.get("unitApiSet") or set()
        if not c_units:
            continue
        inter = len(target_units & c_units)
        union = len(target_units | c_units)
        score = inter / union if union else 0.0
        if score > best_score:
            best_score = score
            best_item = c
    return best_item if best_score >= min_jaccard else None


def pick_augments_for_comp(comp, lookups):
    """依陣容啟動羈絆與海克斯方向優先級，從 Set 19 真實海克斯庫挑選稜彩／金色／銀色推薦"""
    trait_set = {t["apiName"] for t in comp.get("traits", [])}
    priority = comp.get("augmentPriority") or ["econ", "items", "combat"]
    top_cats = set(priority[:2])

    buckets = {"prismatic": [], "gold": [], "silver": []}
    for aug in lookups["augments"]:
        score = 0
        assoc = set(aug.get("associatedTraits") or [])
        if assoc & trait_set:
            score += 5
        if aug["category"] == priority[0]:
            score += 3
        elif aug["category"] in top_cats:
            score += 2
        else:
            score += 1

        if score >= 3:
            buckets[aug["rarity"]].append((score, aug))

    result = {}
    for rarity in ("prismatic", "gold", "silver"):
        buckets[rarity].sort(key=lambda x: (-x[0], x[1]["name"]))
        result[rarity] = [
            {
                "apiName": a["apiName"],
                "name": a["name"],
                "enName": a["enName"],
                "category": a["category"],
                "rounds": a["rounds"],
                "desc": a["desc"],
            }
            for _, a in buckets[rarity][:6]
        ]
    return result


def infer_augment_priority(comp):
    """若該陣容未收錄於 TFT Academy，依營運型態推估合理海克斯方向"""
    if comp.get("emblems"):
        return ["emblem", "items", "combat"]
    if "賭狗" in comp.get("playstyle", ""):
        return ["econ", "combat", "items"]
    return ["econ", "items", "combat"]


def merge_sources(meta_comps, academy_guides, opgg_comps, lookups):
    """將 MetaTFT、TFT Academy 與 OP.GG 三平台數據合併為統一結構"""
    matched_academy = 0
    matched_opgg = 0

    for comp in meta_comps:
        u_set = comp.pop("unitApiSet", set())

        # 合併 TFT Academy（海克斯優先級、專家分級、階段攻略）
        acad = best_match(u_set, academy_guides, min_jaccard=0.36)
        if acad:
            matched_academy += 1
            comp["platformStats"]["tftacademy"] = {
                "tier": acad["tier"],
                "title": acad["title"],
                "playstyle": acad["playstyle"],
                "url": acad["url"],
            }
            if acad["playstyle"]:
                comp["playstyle"] = acad["playstyle"]
            if acad["augmentPriority"]:
                comp["augmentPriority"] = acad["augmentPriority"]
                comp["augmentPrioritySource"] = "tftacademy"
            else:
                comp["augmentPriority"] = infer_augment_priority(comp)
                comp["augmentPrioritySource"] = "inferred"
            comp["tips"] = acad["tips"]
        else:
            comp["augmentPriority"] = infer_augment_priority(comp)
            comp["augmentPrioritySource"] = "inferred"
            comp["tips"] = {"general": "", "stage2": "", "stage3": "", "stage4": ""}

        # 合併 OP.GG（平均名次、吃分率、吃雞率、場次）
        op = best_match(u_set, opgg_comps, min_jaccard=0.40)
        if op:
            matched_opgg += 1
            comp["platformStats"]["opgg"] = {
                "name": op["name"],
                "avgPlace": op["avgPlace"],
                "top4Rate": op["top4Rate"],
                "winRate": op["winRate"],
                "pickRate": op["pickRate"],
                "games": op["games"],
            }
            # 計算雙平台綜合平均名次
            comp["stats"]["combinedAvgPlace"] = round(
                (comp["stats"]["avgPlace"] + op["avgPlace"]) / 2.0, 2
            )
        else:
            comp["stats"]["combinedAvgPlace"] = comp["stats"]["avgPlace"]

        # 匹配 Set 19 真實繁中推薦海克斯
        comp["recommendedAugments"] = pick_augments_for_comp(comp, lookups)

    print(f"[INFO] 合併完成：總計 {len(meta_comps)} 套（對齊 TFT Academy {matched_academy} 套、OP.GG {matched_opgg} 套）")
    return meta_comps


def safe_save(payload):
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    if len(payload.get("comps", [])) < 5 and os.path.exists(OUTPUT_PATH):
        print("[WARN] 本次抓取有效陣容少於 5 套，保留既有 data/meta.json 不覆蓋。")
        return
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[OK] 已寫入正式版 {OUTPUT_PATH}（共 {len(payload['comps'])} 套陣容）")


def main():
    now_iso = datetime.now(timezone.utc).isoformat()
    lookups = load_set19_lookups()
    patch_str, total_boards, meta_comps = fetch_metatft_comps(lookups)
    unlocks = fetch_tftacademy_unlocks(lookups)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            user_agent=HEADERS["User-Agent"],
            viewport={"width": 1440, "height": 900},
            locale="en-US",
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()
        setup_fast_routes(page)

        academy_guides = scrape_tftacademy_comps(page, lookups)
        opgg_comps = scrape_opgg_comps(page, lookups)
        browser.close()

    merged_comps = merge_sources(meta_comps, academy_guides, opgg_comps, lookups)

    payload = {
        "schemaVersion": 2,
        "updatedAt": now_iso,
        "set": 19,
        "patch": patch_str,
        "totalBoards": total_boards,
        "sourceStatus": {
            "metatft": len(meta_comps) > 0,
            "tftacademy": len(academy_guides) > 0,
            "opgg": len(opgg_comps) > 0,
        },
        "sourceCounts": {
            "metatft": len(meta_comps),
            "tftacademy": len(academy_guides),
            "opgg": len(opgg_comps),
        },
        "components": lookups["components"],
        "recipes": lookups["recipes"],
        "emblems": lookups["emblems"],
        "unlocks": unlocks,
        "comps": merged_comps,
    }
    safe_save(payload)


if __name__ == "__main__":
    main()
