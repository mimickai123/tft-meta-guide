import json
import os
from datetime import datetime, timezone
import requests
from playwright.sync_api import sync_playwright

DEBUG_PATH = "data/debug_dump.json"


def summarize(obj, limit=2200):
    if isinstance(obj, dict):
        out = {"type": "dict", "keys": list(obj.keys())[:30]}
        for k, v in obj.items():
            if isinstance(v, dict) and v:
                first_k = next(iter(v))
                out[f"dict_{k}_len"] = len(v)
                out[f"dict_{k}_first_key"] = str(first_k)
                out[f"dict_{k}_first_val"] = str(v[first_k])[:limit]
            elif isinstance(v, list) and v:
                out[f"list_{k}_len"] = len(v)
                out[f"list_{k}_first"] = str(v[0])[:limit]
        out["raw_head"] = str(obj)[:1000]
        return out
    if isinstance(obj, list):
        return {
            "type": "list",
            "len": len(obj),
            "first": str(obj[0])[:limit] if obj else "",
        }
    return {"raw": str(obj)[:limit]}


def fetch_json_direct(url, timeout=20):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/134.0.0.0"}
    try:
        r = requests.get(url, headers=headers, timeout=timeout)
        info = {"status": r.status_code, "url": url}
        if r.status_code == 200:
            data = r.json()
            info["summary"] = summarize(data)
        return info
    except Exception as e:
        return {"status": "error", "url": url, "error": str(e)}


def probe_tftacademy_deep(page):
    """深度探測 TFT Academy 陣容列表與單一陣容內頁的海克斯優先級結構"""
    out = {
        "list_urls": [],
        "list_api_samples": {},
        "list_scripts_hit": [],
        "comp_links": [],
        "list_text": "",
        "detail_url": None,
        "detail_api_samples": {},
        "detail_scripts_hit": [],
        "detail_text": "",
    }
    skip_assets = ("/api/assets/items", "/api/assets/traits", "/api/assets/augments",
                   "/api/assets/unlocks", "/api/assets/champions")

    def make_handler(bucket_urls, bucket_samples):
        def handler(resp):
            try:
                u = resp.url
                if "tftacademy.com" not in u:
                    return
                if any(u.lower().endswith(ext) for ext in (".png", ".jpg", ".webp", ".svg", ".css", ".woff2", ".ico")):
                    return
                ct = resp.headers.get("content-type", "").lower()
                if resp.status == 200 and any(t in ct for t in ("json", "text/plain", "x-component", "javascript")):
                    if not any(sa in u for sa in skip_assets):
                        bucket_urls.append(f"{u} [{ct.split(';')[0]}]")
                        if ("json" in ct or "x-component" in ct or "api." in u or "__data" in u) and len(bucket_samples) < 5:
                            txt = resp.text()
                            if any(kw in txt.lower() for kw in ("tier", "augment", "econ", "combat", "comp", "ashe", "jhin", "kayle")):
                                bucket_samples[u] = txt[:2200]
            except Exception:
                pass
        return handler

    h1 = make_handler(out["list_urls"], out["list_api_samples"])
    page.on("response", h1)
    try:
        page.goto("https://tftacademy.com/tierlist/comps", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(9000)
        page.evaluate("window.scrollTo(0, 1200)")
        page.wait_for_timeout(2000)

        out["comp_links"] = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href*="/tierlist/comps/"]'))
                .map(a => ({ href: a.href, text: (a.innerText || '').trim().slice(0, 120) }))
                .slice(0, 12);
        }""")
        out["list_text"] = page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 3000)")
        out["list_scripts_hit"] = page.evaluate("""() => {
            const hits = [];
            for (const s of document.querySelectorAll('script')) {
                const t = s.textContent || '';
                if (t.length > 200 && /augment|priority|tierlist|playstyle|econ/i.test(t) && /set-?19|ashe|kayle|jhin/i.test(t)) {
                    hits.push(t.slice(0, 2200));
                    if (hits.length >= 2) break;
                }
            }
            return hits;
        }""")
    except Exception as e:
        out["list_error"] = str(e)
    finally:
        page.remove_listener("response", h1)

    # 若找到陣容連結，進入第一套陣容內頁探測海克斯優先級
    if out["comp_links"]:
        detail_url = out["comp_links"][0]["href"]
        out["detail_url"] = detail_url
        h2 = make_handler([], out["detail_api_samples"])
        page.on("response", h2)
        try:
            page.goto(detail_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(6000)
            out["detail_text"] = page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 3000)")
            out["detail_scripts_hit"] = page.evaluate("""() => {
                const hits = [];
                for (const s of document.querySelectorAll('script')) {
                    const t = s.textContent || '';
                    if (t.length > 200 && /augment|priority|econ|combat|items/i.test(t)) {
                        hits.push(t.slice(0, 2200));
                        if (hits.length >= 2) break;
                    }
                }
                return hits;
            }""")
        except Exception as e:
            out["detail_error"] = str(e)
        finally:
            page.remove_listener("response", h2)

    out["list_urls"] = out["list_urls"][:25]
    return out


def probe_opgg_zh(page):
    """探測 OP.GG 繁體中文頁面，確認數據與 Set 19 繁中翻譯"""
    out = {"url": "https://tft.op.gg/zh_tw/meta-trends/comps", "scripts_hit": [], "dom_sample": ""}
    try:
        page.goto(out["url"], wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(7000)
        out["dom_sample"] = page.evaluate("""() => {
            const txt = document.body ? document.body.innerText : '';
            const idx = txt.search(/平均|Avg|勝率|前四|吃分/);
            return idx > 0 ? txt.slice(Math.max(0, idx - 400), idx + 2200) : txt.slice(1000, 3500);
        }""")
        out["scripts_hit"] = page.evaluate("""() => {
            const hits = [];
            for (const s of document.querySelectorAll('script')) {
                const t = s.textContent || '';
                if (t.includes('__next_f') && (t.includes('avg_place') || t.includes('top4') || t.includes('Ashe') || t.includes('艾希'))) {
                    hits.push(t.slice(0, 2000));
                    if (hits.length >= 2) break;
                }
            }
            return hits;
        }""")
    except Exception as e:
        out["error"] = str(e)
    return out


def main():
    os.makedirs("data", exist_ok=True)
    result = {
        "probedAt": datetime.now(timezone.utc).isoformat(),
        "metatft_comps_data": fetch_json_direct("https://api-hc.metatft.com/tft-comps-api/comps_data?queue=1100"),
        "metatft_unit_items": fetch_json_direct("https://api-hc.metatft.com/tft-comps-api/unit_items_processed"),
        "metatft_zh_tw_lookup": fetch_json_direct("https://data.metatft.com/lookups/TFTSet19_latest_zh_tw.json"),
        "cdragon_pbe_zh_tw": None,
    }

    # 檢查 CommunityDragon PBE 是否已有 Set 19 繁中資料
    try:
        r = requests.get("https://raw.communitydragon.org/pbe/cdragon/tft/zh_tw.json", timeout=20)
        if r.status_code == 200:
            sets = r.json().get("sets", {})
            result["cdragon_pbe_zh_tw"] = {"status": 200, "set_keys": list(sets.keys())}
        else:
            result["cdragon_pbe_zh_tw"] = {"status": r.status_code}
    except Exception as e:
        result["cdragon_pbe_zh_tw"] = {"error": str(e)}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
            viewport={"width": 1440, "height": 900},
            locale="zh-TW",
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()

        result["tftacademy_deep"] = probe_tftacademy_deep(page)
        result["opgg_zh"] = probe_opgg_zh(page)
        browser.close()

    with open(DEBUG_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"[OK] 第二階段精準探測完成: {DEBUG_PATH}")


if __name__ == "__main__":
    main()
