一、VPS 一键部署
如果你的 VPS 已安装 Git、Docker 和 Docker Compose，直接执行：
cd /opt && git clone https://github.com/wangai14/StorePick.git && cd StorePick && docker compose up -d --build
二、访问工作台
当前版本没有登录验证，默认仅监听本机，建议通过 SSH 隧道访问。

在你自己电脑的 PowerShell 执行：
ssh -N -L 18731:127.0.0.1:8731 root@你的VPS公网IP
保持窗口运行，浏览器打开：

http://127.0.0.1:18731
三、后续一键更新
cd /opt/StorePick && git pull --ff-only && docker compose up -d --build
四、常用管理命令
操作	命令（项目目录内执行）
查看状态	docker compose ps
查看日志	docker compose logs -f
重启服务	docker compose restart
停止服务	docker compose down
启动服务	docker compose up -d
- 部署目录：/opt/StorePick
- 数据目录：/opt/StorePick/data
- 服务端口：8731
- 数据持久化：已配置
- 容器自动重启：已配置
建议下一步增加管理员登录、密码验证、域名访问和 HTTPS 支持，这样就可以直接通过公网域名访问，适合长期部署在 VPS 上。
# StorePick · 本地商品采集工作台

StorePick 是一款供单人使用的独立站商品采集工具。粘贴公开商品或目录链接，检查图片、SKU 和价格，在本地商品库中修改并导出。无需云端账号，采集记录保存到 SQLite。

**Python 3.11 · FastAPI · SQLite · 原生 HTML / JavaScript**

## 快速启动

在项目根目录选择一种方式运行，然后访问 [本地工作台](http://127.0.0.1:8731/)。

### Windows

安装 Python 3.11 并将 Python 加入 PATH，双击 `start.cmd`。首次运行会创建虚拟环境并联网安装依赖。保留终端窗口，按 Ctrl+C 停止。

### macOS / Linux

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

### Docker Compose

```sh
docker compose up -d --build
# 停止
docker compose down
```

默认仅将端口 8731 映射到本机。基础配置默认不启用登录，请勿直接暴露到公网。不要让多个应用实例同时使用同一数据库。

## V2.4：VPS、渲染、整店与素材包

**已有用户先备份 data 目录。** 默认 Compose 映射仍是 127.0.0.1:8731，适合本机或 SSH 隧道。默认无账号；不要直接发布 8731 端口。VPS 公开访问推荐使用下面的独立配置。VPS 与本机数据库互相独立，Git 更新不会传输商品和快照。

### HTTPS 域名部署（可选）

准备指向 VPS 的域名、可用的 80/443 端口和 Docker Compose v2。首次运行在项目根目录创建 .env（如已存在，手动合并并保留旧配置）。不要把密码提交到 Git。

~~~sh
umask 077
test ! -e .env && printf 'STOREPICK_DOMAIN=shop.example.com\nSTOREPICK_USER=admin\nSTOREPICK_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env
~~~

将 shop.example.com 改成自己的域名，只填主机名。密码保存在 .env 中，请妥善保管。使用下面的命令启动或更新：

~~~sh
docker compose -f compose.yaml -f compose.vps.yaml up -d --build
~~~

Caddy 反向代理到应用，访问 https://你的域名 后由浏览器提示管理员 HTTP Basic 登录。仅通过 HTTPS 或本机隧道使用。已配置域名时，密码不足 16 位会导致应用拒绝启动。已有反向代理占用端口时不要启动第二个 Caddy，只使用基础 Compose、设置上述环境变量，并在自己的代理上启用 HTTPS、传递原始 Host。/healthz 仅返回服务和数据库可用状态，免登录。STOREPICK_WORKERS 可设置为 1–6，默认 3。

### 采集引擎

- 静态（默认）：无需浏览器。整店模式从首页寻找常见分类链接、商品站点地图和下一页。勾选「仅新增」按历史成功链接过滤，忽略常见跟踪参数，不会更新旧商品价格。每个入口扫描上限 500 页，不保证整店完整覆盖。
- 自动：静态单品缺少图、描述、SKU 或价格时尝试 Chromium 补充；目录没有发现链接时也会再试。动态：优先渲染 HTML。为控制资源，渲染一次一个页面，只放行有限的同站及指定 CDN 脚本与 GET 数据请求，不复用登录状态，不支持所有动态网页。
- 本机可在虚拟环境安装：python -m pip install -r requirements-browser.txt，再执行 python -m playwright install --only-shell chromium，重启服务。Linux 可能还需要浏览器系统依赖。
- Docker 可选：在上面的 Compose 命令中，紧跟其他 -f 参数追加 -f compose.browser.yaml。此配置以非 root 用户运行，默认 UID/GID 1000，启动前确保 data 目录及已有数据库对该用户可读写，可通过 STOREPICK_UID、STOREPICK_GID 调整。主机须支持 Chromium 沙箱和用户命名空间；请参阅 [Playwright 的 Docker 说明](https://playwright.dev/python/docs/docker)。环境不兼容时使用静态模式。

### 素材与快照

- 在商品库选择 1–20 件商品，点击「打包素材」。后台处理后在「素材与备份」下载 ZIP。包含商品 JSON、图片、可直接下载的 MP4/WebM 以及 manifest.json。每个商品内相同链接只下载一次，清单记录对应关系及失败项。单文件最多 32 MiB，单包最多 500 个素材条目、300 MiB 素材。只打包已存链接，旧记录缺视频时需重新采集。仅处理有权下载的内容。
- 素材包放在 data/archives/，约 24 小时后清理。数据快照放在 data/backups/，按 UTC 日期每日生成，保留最近 7 个自动快照，手动快照单独保存。快照不含素材包和配置。请另存异机副本，恢复时先停服并保存原目录，再将所选快照复制为干净 data 目录中的 jobs.db。

## 从链接到导出

1. **新建采集**：粘贴链接，或导入 UTF-8 CSV、TXT、XLSX。XLSX 读取活动表前 3000 行、50 列中的明文链接。每批最多 500 个单品或 5 个目录。
2. **目录发现**：按商品路径、下一页和商品 sitemap 发现链接。每个目录默认 30 件，可设 1–10000 件，扫描上限 500 页。上限不是整店覆盖保证，建议先小批量验证。
3. **任务管理**：最多同时处理三个不同主机的任务。同一主机串行，访问间隔至少 1.2 秒。可暂停、继续、取消或重试失败项。目录扫描完成后逐件保存，重启会跳过已保存的商品；扫描阶段中断则重新扫描。
4. **商品库**：按标题、SKU、品牌或网址搜索，收藏商品，核对缺失字段，修改标题、描述、价格和规格。编辑只影响本地记录和导出，不会发布到店铺。
5. **导出**：跨页选择最多 500 件商品，导出标准 CSV、JSON 或 Shopify 57 列草稿 CSV。标准 CSV 按变体拆行。Shopify 模板支持最多三个选项，不进行汇率换算。导入前请核对市场、币种、价格、规格与图片。

## V2.1：补采和导出校验

- 商品库可查看字段完整度，选中 1–20 件商品后点击「补采缺失字段」。补采会重新请求原页面，按唯一 SKU 或规格匹配，冲突时跳过，不覆盖非空价格和手动描述。每件商品独立保存，运行时请保持页面开启。该功能不是实时更新价格或库存。
- 识别详情区长图、表格、部分商品原始规格名及原价。JSON 保留清理后的详情 HTML 和图片链接。修改文字描述后，Shopify 导出将使用修改后的文字和详情图；旧商品需主动补采才会出现新增字段。
- Shopify 草稿导出检查售价、币种、重复商品和重复选项，不支持混合币种。价格请填写单一数字，如 1299.90。币种需使用三位代码；不会换汇。文件经过本地校验不代表已通过真实店铺导入。需要核对原始字段时，请先导出标准 CSV 或 JSON。
- 评分按字段是否缺失扣分：价格 25、币种 10、SKU 10、商品图 15、描述 15、规格 10、变体图 10、重复规格 5。仅有多个变体时才检查规格和变体图。

## 支持范围

内置 27 种平台识别与解析规则，支持自动识别和手动指定。**目前仅 Shopline 使用真实商品和目录完成过小批量验证**，其余规则仍需实站验证。规则列表见 [platforms.py](platforms.py)。

- 仅读取公开 HTML、结构化商品数据和部分公开商品 JSON，静态模式不执行页面 JavaScript。动态渲染或需要登录的页面可能缺少数据。
- “字段齐全”仅表示通过缺失项检查，不保证内容准确。图片保存为链接，浏览时会请求原站。
- Shopify 模板未做真实店铺导入验证，万件目录未进行满量压力测试。
- 请遵守目标网站的使用条款与访问限制，仅采集并使用有权处理的内容。

## 数据与备份

数据库默认位于 `data/jobs.db`。升级前先停止服务，复制整个 `data/` 目录备份。首次启动新版会迁移旧版记录。数据库、虚拟环境、日志和 CSV 文件默认排除在 Git 之外。

## 开发与测试

在安装依赖的虚拟环境中运行：

```sh
python -m unittest -v
```

测试使用本地样例与临时数据库，覆盖解析、翻页、导出、队列调度、重试、续采与数据迁移。提交适配器时请附上脱敏的最小 HTML 样例与回归测试，勿提交真实采集记录、凭据或个人信息。

## 开源协议

[MIT License](LICENSE) © 2026 wangai14
