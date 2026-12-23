"""从 logo.svg 输出各平台图标。需 pip install playwright 并安装 chromium。"""
import os
from pathlib import Path
from xml.etree import ElementTree as ET

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "icons"


def render(page, name, size, *, full_bleed=False, maskable=False):
    svg = ET.parse(OUT / "logo.svg").getroot()
    svg.set("width", str(size))
    svg.set("height", str(size))
    if full_bleed or maskable:
        svg.find(".//*[@id='background']").set("rx", "0")
    if maskable:
        # 安卓可裁成圆形，主体必须留在半径 40% 的安全区内。
        svg.find(".//*[@id='mark']").set("transform", "translate(256 256) scale(.8) translate(-256 -256)")
    page.set_viewport_size({"width": size, "height": size})
    page.set_content("<style>body{margin:0}</style>" + ET.tostring(svg, encoding="unicode"))
    page.screenshot(path=OUT / name, omit_background=True)


if __name__ == "__main__":
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        page = browser.new_page()
        render(page, "icon-192.png", 192)
        render(page, "icon-512.png", 512)
        render(page, "icon-maskable-512.png", 512, maskable=True)
        render(page, "apple-touch-icon.png", 180, full_bleed=True)
        browser.close()
