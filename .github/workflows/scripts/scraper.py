import json
import os
from datetime import datetime, timezone
import requests
from playwright.sync_api import sync_playwright

OUTPUT_PATH = "data/meta.json"
DEBUG_PATH = "data/debug_dump.json"
CDRAGON_ZH_TW = "https://raw.communitydragon.org/latest/cdragon/tft/zh_tw.json"


def load_zh_tw_dictionary():
    """從 CommunityDragon 抓取最新賽季的繁體中文英雄、裝備與海克斯對照表"""
    mapping = {"units": {}, "items": {}, "augments": {}, "latestSet": None}
    try:
        resp = requests.get(CDRAGON_ZH_TW, timeout=25)
        resp.raise_for_status()
        raw = resp.json()

        for item in raw.get("items", []):
            api_name = item.get("apiName", "")
            name = item.get("name", "")
            if api_name and name:
                if "Augment" in api_name:
                    mapping["augments"][api_name] = name
                else:
                    mapping["items"][api_name] = name

        sets = raw.get("sets", {})
        numeric_keys = [int(k) for k in sets.keys() if k.isdigit()]
        if numeric_keys:
            latest_key = str(max(numeric_keys))
            mapping["latestSet"] = latest_key
            for champ in sets[latest_key].get("champions", []):
                api_name = champ.get("apiName", "")
                name = champ.get("name", "")
                if api_name and name:
                    mapping["units"][api_name] = {
                        "name": name,
                        "cost": champ.get("cost", 1),
                    }
    except Exception as e:
        print(f"[WARN] CommunityDragon 語系載入失敗: {e}")
    return mapping


def summarize_json(obj, max_chars=1800):
    """將抓到的 JSON 濃縮成結構與樣本，避免 debug_dump 過大導致手機不好複製"""
    summary = {}
    if isinstance(obj, dict):
        summary["type"] = "dict"
        summary["keys"] = list(obj.keys())[:30]
        # 若有 list 欄位，取出第一筆當樣本
        for k, v in obj.items():
            if isinstance(v, list) and len(v) > 0:
                summary[f"sample_{k}_len"] = len(v)
                summary[f"sample_{k}_first"] = str(v[0])[:600]
                break
        summary["preview"] = str(obj)[:max_chars]
    elif isinstance(obj, list):
        summary["type"] = "list"
        summary["length"] = len(obj)
        summary["first_item"] = str(obj[0])[:max_chars] if obj else ""
    else:
        summary["preview"] = str(obj)[:max_chars]
    return summary


def probe_site(page, name, url, keywords):
    """通用探測函式：攔截網站背景 JSON、檢查 __NEXT_DATA__ 與頁面文字"""
    result = {
        "site": name,
        "url": url,
        "status": "ok",
        "title": "",
        "all_json_urls": [],
        "matched_json_samples": {},
        "next_data_keys": [],
        "next_data_preview": "",
        "dom_text_preview": "",
    }

    def handle_response(response):
        try:
            r_url = response.url
            ctype = response.headers.get("content-type", "").lower()
            if response.status == 200 and ("json" in ctype or r_url.endswith(".json")):
                result["all_json_urls"].append(r_url)
                lower_url = r_url.lower()
                if any(kw in lower_url for kw in keywords):
                    if len(result["matched_json_samples"]) < 4:
                        data = response.json()
                        result["matched_json_samples"][r_url] = summarize_json(data)
        except Exception:
            pass

    page.on("response", handle_response)
    try:
        # 改用 domcontentloaded + 固定等待，避免被網站廣告請求卡死逾時
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(7000)
        result["title"] = page.title()

        # 檢查 Next.js 內嵌資料
        next_data = page.evaluate("""() => {
            const el = document.getElementById('__NEXT_DATA__');
            if (!el) return null;
            try { return JSON.parse(el.textContent); } catch { return null; }
        }""")
        if isinstance(next_data, dict):
            page_props = next_data.get("props", {}).get("pageProps", {})
            result["next_data_keys"] = list(page_props.keys())[:30]
            result["next_data_preview"] = str(page_props)[:1800]

        # 抓取可見文字前段，確認是否遇到 Cloudflare 驗證或已正常渲染陣容
        body_text = page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 2000)")
        result["dom_text_preview"] = body_text.strip()

    except Exception as e:
        result["status"] = f"error: {e}"
        print(f"[WARN] {name} 探測異常: {e}")
    finally:
        page.remove_listener("response", handle_response)

    # 限制網址清單數量避免檔案過長
    result["all_json_urls"] = result["all_json_urls"][:35]
    return result


def main():
    os.makedirs("data", exist_ok=True)
    zh_dict = load_zh_tw_dictionary()
    now_iso = datetime.now(timezone.utc).isoformat()

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/134.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 900},
            locale="en-US",
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        # 隱藏 webdriver 旗標降低被反爬蟲攔截機率
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()

        metatft_probe = probe_site(
            page,
            "metatft",
            "https://www.metatft.com/comps",
            ["comp", "stat", "cluster", "meta", "tier", "data"],
        )
        academy_probe = probe_site(
            page,
            "tftacademy",
            "https://tftacademy.com/tierlist/comps",
            ["comp", "tier", "guide", "meta", "augment", "api", "data"],
        )
        opgg_probe = probe_site(
            page,
            "opgg",
            "https://tft.op.gg/meta-trends/comps",
            ["comp", "meta", "deck", "trend", "tier", "api"],
        )

        browser.close()

    # 寫入雲端探測檔供手機複製回傳
    debug_dump = {
        "probedAt": now_iso,
        "cdragonLatestSet": zh_dict.get("latestSet"),
        "cdragonUnitCount": len(zh_dict.get("units", {})),
        "sites": {
            "metatft": metatft_probe,
            "tftacademy": academy_probe,
            "opgg": opgg_probe,
        },
    }
    with open(DEBUG_PATH, "w", encoding="utf-8") as f:
        json.dump(debug_dump, f, ensure_ascii=False, indent=2)
    print(f"[OK] 已產出雲端探測檔: {DEBUG_PATH}")

    # 若尚未存在 meta.json，先建立初始結構避免前端 404
    if not os.path.exists(OUTPUT_PATH):
        init_meta = {
            "updatedAt": now_iso,
            "status": "probe_mode",
            "comps": [],
        }
        with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
            json.dump(init_meta, f, ensure_ascii=False, indent=2)
        print(f"[OK] 已建立初始 {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
