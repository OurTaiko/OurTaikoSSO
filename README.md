# OurTaikoSSO

数据库表、字段、索引和认证数据生命周期见 [数据库结构文档](https://github.com/OurTaiko/OurTaikoLogs/blob/main/OurTaikoSSO/docs/DATABASE.md)。

独立账号中心：Django 5.2 LTS 一体化页面和后端，Django OAuth Toolkit 提供 OIDC 授权码 + PKCE。游戏通过受保护的服务端兼容接口认证，YataiDON 的登录协议不需要改变。

正式账号中心：**https://sso.ourtaiko.org**。其他平台接入请阅读 **[中文接入教程](https://github.com/OurTaiko/OurTaikoLogs/blob/main/OurTaikoSSO/docs/INTEGRATION.md)**，包含管理员登记应用、向接入方交付配置、网站登录回调、会话撤销和可信游戏后端接入。

## 本地运行

默认地址 **http://127.0.0.1:8090**。开发数据库为本机 PostgreSQL 的 `ourtaiko_sso_dev`，与原来的 `ourtaiko_fanmade` 分开。依赖由 `uv.lock` 固定，需要 Python 3.12+、uv 和 PostgreSQL。

```sh
uv sync --frozen
.venv/bin/python scripts/setup_dev.py
# PostgreSQL 已启动的情况下，仅首次创建：
createdb ourtaiko_sso_dev
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_dev
sh scripts/dev.sh
```

本机 Python 也可使用 Codex 随附的运行时，首次安装时传给 `uv sync --python <python路径>`。开发环境的 `.env`、签名私钥、客户端密钥和数据库文件都不提交。`setup_dev.py` 不覆盖已有文件；`seed_dev` 不重置现有账号密码或客户端密钥。

测试账号的登录名为 `ssoDev`，随机生成的密码在 **`.data/dev-access.txt`**。服务凭证在 `.data/dev-clients.json`。文件权限为 0600。测试账号没有管理员权限；需要后台管理时使用 `manage.py createsuperuser` 单独创建管理员。

本机已有 PostgreSQL 集群可通过以下命令启动，不要重新 initdb：

```sh
/opt/homebrew/opt/postgresql@18/bin/pg_ctl -D /opt/homebrew/var/postgresql@18 -l /tmp/ourtaiko-postgresql.log start
```

没有 PostgreSQL 时，可将 `DATABASE_URL` 设置成 `sqlite:///<绝对路径>/.data/dev.sqlite3` 进行本地开发；自动测试始终使用隔离的内存数据库。

## 已实现

- 注册、验证邮箱和重发验证链接；首次激活要求 POST 确认。
- 登录、退出、昵称修改；查看稳定用户 ID、登录名、邮箱验证状态。
- 邮箱验证码登录：登录页切换到「邮箱验证码登录」，向已验证邮箱发送 6 位一次性验证码（10 分钟、最多 5 次尝试），没有密码的账号也能登录；`EMAIL_CODE_LOGIN_ENABLED=false` 关闭。
- 绑定哔哩哔哩账号：在「应用授权」页把一次性验证码写进哔哩哔哩签名，证明账号是自己的；可以自己解绑。`BILIBILI_LINK_ENABLED=true` 打开，默认关闭。
- 修改密码、通过已验证邮箱重置密码。修改密码撤销游戏/OAuth 凭证和其他浏览器会话。
- 浏览器与游戏登录列表、单个会话撤销、退出所有设备。
- OurTaikoPlay 可用系统浏览器授权登录。打开游戏发起请求，在账号中心核对游戏屏幕上的验证码、账号和设备后确认；拒绝后可在游戏里重新发起。
- 网站 OIDC 授权登录、RS256 ID token、发现文档、JWKS、UserInfo、授权撤销。
- 本地演示应用：账号概览底部“开始体验”，完成授权码 + PKCE、签名/issuer/audience/nonce 校验及 UserInfo 查询。
- 游戏认证内部 API：按服务签发 64 位十六进制 token、验证、撤销、批量公开昵称查询。
- 业务后端的通知邮件（`POST /internal/v1/users/mail`）：应用打开「允许给用户发通知邮件」后，可以请账号中心给某个账号的已验证邮箱发一封通知，自己看不到地址；同一个邮件 ID 只发一次。
- 服务之间的 token 隔离、应用级管理权限、浏览器 CSRF、账号/IP 登录限流。
- 保留原用户 ID 和 bcrypt 密码哈希的本地 Fanmade 导入工具。

页面不依赖外部 CDN、字体、JavaScript 框架或前端构建服务。

## 开发邮件

默认使用文件后端，注册验证（含重发）、登录验证码和密码重置邮件写入 **`.data/emails/`**。每封邮件按收件人的语言生成纯文本和 HTML 两个版本（`multipart/alternative`）。登录验证码只在发起登录的页面输入。验证邮箱需要在打开链接后确认，重置密码需要在打开链接后设置新密码。重置密码只发送到已验证邮箱；导入的历史未验证邮箱不会获得密码重置权限。

完成本地初始化并安装 GNU gettext 后，可直接预览三类邮件。预览使用虚构的链接和验证码，不查询账号，也不连接 SMTP。

```sh
.venv/bin/python manage.py compilemessages -i .venv
.venv/bin/python manage.py preview_emails
```

在 `.data/email-previews/<语言>/` 下对照查看 `verify`、`login_code` 和 `reset` 的 `.txt` 与 `.html` 文件。支持 `zh-hans`、`en`、`ja` 和 `ko`。修改翻译后重新编译再预览。

邮件主题与两种正文放在 [templates/accounts/email/](templates/accounts/email/)，共用 `base.html` 和 `button.html`。调用方生成一次链接或验证码，连同有效分钟数交给 [accounts/mail.py](accounts/mail.py)。纯文本保留完整地址，HTML 按钮使用同一地址。邮件不加载外部图片或脚本。

真正发送邮件时在 `.env` 配置 `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` 及 SMTP 参数。不要直接复制或提交原服务的 SMTP 密码。 注册验证、邮箱验证码登录、找回密码、业务通知四类邮件可以各用一个发信地址（`EMAIL_VERIFY_FROM`、`EMAIL_LOGIN_CODE_FROM`、`EMAIL_RESET_FROM`、`EMAIL_NOTICE_FROM` 及对应的 `_PASSWORD`），没配的类型沿用共用账号，见 `.env.example`。

## 导入已有测试账号

`.env` 中 `FANMADE_SOURCE_DATABASE_URL` 指向原本机测试库。源连接强制只读，导入使用事务，默认只做演练：

```sh
.venv/bin/python manage.py import_fanmade
.venv/bin/python manage.py import_fanmade --apply
```

保留原用户 ID、登录名、昵称、密码哈希、邮箱及验证状态、注册时间。原来的 Fanmade 管理员映射为该应用的角色，不授予 SSO 管理员或 ESE 管理员权限。bcrypt 哈希直接兼容验证，成功登录后升级为 Django 默认密码哈希；不需要原密码。

重复导入跳过已存在的 ID，不覆盖 SSO 中修改过的资料或密码。名称/邮箱/ID 冲突会回滚整次导入。旧会话不迁移，需要重新登录。这里是一次性迁移副本，不做双向同步；上线切换时必须冻结旧系统的账号写入，再进行最后导入与切换。

## 游戏后端接入

详见 [API.md](https://github.com/OurTaiko/OurTaikoLogs/blob/main/OurTaikoSSO/docs/API.md)。机器可读的接口说明是 [docs/openapi.json](docs/openapi.json)（OpenAPI 3.0，可以直接导入 Swagger UI、Postman 等）：它由 `python manage.py export_openapi` 从路由导出，不要手工修改；改了接口就在 `accounts/openapi.py` 里改对应的说明再导出一次，测试会核对文件是不是最新的。Fanmade/ESE 的公开 `/api/v1/game/login` 保持不变，由它们的后端调用：

```text
POST /internal/v1/game/login
X-Service-ID: fanmade
X-Service-Key: <该服务的私有密钥>
Content-Type: application/json

{"username":"玩家登录名","password":"玩家密码"}
```

成功响应保持现有 `user / accessToken / expiresIn` 结构。业务后端在需要身份时调用 introspect，使用返回的 `user.id` 保存业务记录，不接受客户端声明的用户 ID。服务密钥只保存在业务后端，不能打包进 YataiDON 或网页。

Fanmade 网站和后端已接入本 SSO；YataiDON 沿用 Fanmade 游戏 API，由业务后端转接认证。ESE 曲库服务不属于本项目，不能由这些兼容接口推断其已经上线。

## 网站接入

完整步骤见 [中文接入教程](https://github.com/OurTaiko/OurTaikoLogs/blob/main/OurTaikoSSO/docs/INTEGRATION.md)。生产发现文档：`https://sso.ourtaiko.org/.well-known/openid-configuration`；本地为 `http://127.0.0.1:8090/.well-known/openid-configuration`。每个网站注册单独的 confidential client 和明确的回调地址；使用 Authorization Code + S256 PKCE，请求 `openid profile`。业务端校验 state、nonce、签名、issuer、audience、有效期并建立自己的会话。

`sub` 是稳定的 32 位用户 ID。`profile` scope 提供 nickname、preferred_username 和 locale，不提供邮箱或全局管理员权限。第三方应用公开自助注册未启用；由管理员配置客户端。游戏兼容认证与 OIDC 授权流程是两套端点，使用不同凭证。

撤销授权会撤销 SSO 保存的凭证，但不自动删除外部网站已建立的本地会话；接入方需要落实会话过期和撤销策略。当前未实现跨站 back-channel logout。

## 验证与维护

```sh
.venv/bin/python manage.py test accounts --settings=config.test_settings
.venv/bin/ruff check .
.venv/bin/python manage.py check
.venv/bin/python manage.py smoke_live # 服务运行时，使用临时账号验证真实 HTTP/PostgreSQL 链路
.venv/bin/python manage.py cleanup_auth
```

测试覆盖原游戏响应格式、服务密钥、token 受众/过期/撤销、权限隔离、资料同步、CSRF、限流、注册验证、密码修改/找回、旧 bcrypt 兼容、OIDC 签名/PKCE/一次性授权码及非法回调。

`cleanup_auth` 清理已过期会话、授权 token 和限流记录，部署后适合每天运行。`/healthz` 检查进程，`/readyz` 检查数据库连接。

## 部署与接入边界

项目已有生产部署。技术文档与发布记录放在私有仓库 OurTaikoLogs 的 `OurTaikoSSO/`（当前待办在那里的 `AGENTS.md`）；状态记录见 [生产部署记录](https://github.com/OurTaiko/OurTaikoLogs/blob/main/OurTaikoSSO/docs/PRODUCTION.md)，部署方法见 [部署说明](deploy/README.md)。独立部署需配置 HTTPS、服务凭证及允许的回调地址，设置 `DJANGO_DEBUG=false`，使用生产 WSGI/ASGI 服务和静态资源托管。代理来源头默认不受信任；业务后端和入口代理还应对原始客户端的登录请求限流。

不能通过给多个网站共享 `.ourtaiko.org` Cookie 来代替 OIDC。业务后端无需连接用户数据库，昵称通过受保护的批量接口获取，可在业务服务内短暂缓存。

参考：[Django 认证](https://docs.djangoproject.com/en/5.2/topics/auth/default/)、[OAuth Toolkit OIDC](https://django-oauth-toolkit.readthedocs.io/en/stable/oidc.html)。

## 已接入 Fanmade

相邻 `../Fanmade/backend` 与 `../Fanmade/frontend` 已使用本项目认证。网站地址为 http://127.0.0.1:5173；完整启动/迁移说明见 [Fanmade SSO 接入](../Fanmade/backend/docs/SSO.md)。`seed_dev` 也登记 `ourtaiko-fanmade-web` 客户端和精确回调 URI。网站登录采用 OIDC + PKCE，游戏仍沿用原 API，由后端转接 SSO。

运行 `.venv/bin/python manage.py smoke_fanmade` 可验证真实的登录、上传、游戏成绩、昵称同步和密码撤销；仅允许本地独立开发库，完成后清理本次记录。
