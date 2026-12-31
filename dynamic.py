"""Opt-in rendering. Serve the original document from memory; mediate subresources."""
import importlib.util
import os
import threading
import time
from urllib.parse import urlsplit

lock=threading.Lock()

def available():
    return importlib.util.find_spec('playwright') is not None and os.getenv('STOREPICK_RENDER','1')=='1'

def render(url,source):
    if not available():raise ValueError('动态引擎未安装，请查看部署说明')
    from playwright.sync_api import sync_playwright
    from collector import fetch
    host=urlsplit(url).hostname
    with lock,sync_playwright() as pw:
        try:
            browser=pw.chromium.launch(headless=True,chromium_sandbox=True,timeout=20000,
                proxy={'server':'http://127.0.0.1:1'},args=['--disable-background-networking','--disable-quic','--disable-extensions','--force-webrtc-ip-handling-policy=disable_non_proxied_udp'])
        except Exception as exc:
            raise ValueError('Chromium 启动失败，请检查浏览器安装及沙箱配置') from exc
        try:
            ctx=browser.new_context(service_workers='block',accept_downloads=False)
            deadline=time.monotonic()+22
            budget=[18,12000000]
            first=[True]
            def handle(route):
                req=route.request
                if first[0] and req.resource_type=='document':
                    first[0]=False
                    return route.fulfill(status=200,body=source,content_type='text/html; charset=utf-8')
                p=urlsplit(req.url)
                trusted=p.hostname==host or p.hostname in ('cdn.shopify.com','cdn.shopline.com','img.myshopline.com')
                if not trusted or req.method!='GET' or req.resource_type not in ('script','xhr','fetch') or time.monotonic()>deadline or min(budget)<=0:
                    return route.abort()
                budget[0]-=1
                try:
                    _,raw=fetch(req.url,restricted_host=p.hostname)
                    budget[1]-=len(raw)
                    if budget[1]<0:return route.abort()
                    return route.fulfill(status=200,body=raw,content_type='application/javascript' if req.resource_type=='script' else 'application/json')
                except Exception:return route.abort()
            ctx.route('**/*',handle)
            ctx.route_web_socket('**/*',lambda ws:ws.close())
            page=ctx.new_page()
            page.goto(url,wait_until='domcontentloaded',timeout=30000)
            try:page.wait_for_load_state('networkidle',timeout=4500)
            except Exception:pass
            page.wait_for_timeout(600)
            rendered=page.content()
            if len(rendered)>8000000:raise ValueError('渲染页面过大')
            return rendered
        finally:browser.close()
