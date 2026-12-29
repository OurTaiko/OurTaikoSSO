"""The account center's programmatic interface as an OpenAPI 3.0 document.

`build()` walks the URL configuration, so the paths are the routes that exist. For a route made
by `service_endpoint` or `game_endpoint` the method, the credentials, the capability an
Application needs and the answers every such route gives are read from the decorator. What a
decorator cannot know (the fields a view takes and answers, and its own refusals) is written
here beside the path, because the views check their input by hand. `build()` fails when a route
of either decorator has no description or a description names no route, and
`docs/openapi.json` is what `manage.py export_openapi` writes from it; a test keeps the file in
step.

Pages for people (sign-in, profile, the game's confirmation page) are not part of the document.
"""

import re

from django.conf import settings
from django.urls import URLPattern, URLResolver, get_resolver

from .api import TOKEN_TTL
from .models import ApplicationAccess

VERSION = "1"

HEX32 = "^[0-9a-f]{32}$"
HEX64 = "^[0-9a-f]{64}$"


def text(description, **more):
    return {"type": "string", "description": description, **more}


def obj(properties, optional=(), **more):
    """A JSON object whose fields are all required unless named in `optional`."""
    schema = {"type": "object", "properties": properties, **more}
    required = [name for name in properties if name not in optional]
    if required:
        schema["required"] = required
    return schema


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


USER_ID = text("账号 ID，32 位小写十六进制。", pattern=HEX32)
AVATAR = text("头像地址；没有头像时为空字符串。")
LANGUAGE = text("偏好语言。", enum=[code for code, _name in settings.LANGUAGES])
SESSION_TOKEN = text("某个业务服务的游戏会话令牌，64 位小写十六进制。", pattern=HEX64)
ACCOUNT_TOKEN = text("游戏账号令牌，64 位小写十六进制；只发给账号中心。", pattern=HEX64)
EXPIRES_AT = text("到期时间。", format="date-time")
OK = obj({"ok": {"type": "boolean", "enum": [True]}})

SCHEMAS = {
    "Problem": obj(
        {"code": text("稳定的错误代码，调用方按它分支。"), "message": text("给人看的中文说明，不要解析。")},
        description="除外源接口以外，所有 JSON 接口的失败答复。",
    ),
    "Envelope": obj(
        {
            "code": text("成功时为 `OK`，否则是错误代码。"),
            "message": text("给人看的中文说明；成功时为空字符串。"),
            "data": {"type": "object", "nullable": True, "description": "成功时的内容；失败时为 null。"},
        },
        description="外源接口（`/internal/v1/external/`）的答复：成功和失败都是这个外形，从不缓存。",
    ),
    "ServiceUser": obj(
        {
            "id": USER_ID,
            "username": text("登录名，保持注册时的大小写。"),
            "nickname": text("昵称。"),
            "avatarUrl": AVATAR,
            "preferredLanguage": LANGUAGE,
            "emailVerified": {"type": "boolean"},
            "isAdmin": {"type": "boolean", "description": "是否是调用方这个应用的管理员。"},
            "socialAccounts": {
                "type": "array",
                "items": obj(
                    {
                        "provider": {"type": "string", "enum": ["bilibili"]},
                        "id": text("平台账号的 ID（哔哩哔哩是 UID）。"),
                    }
                ),
                "description": "账号已绑定（已验证）的社交平台账号，按平台名称排序；不给出平台昵称。",
            },
        },
        description="业务服务看到的账号。",
    ),
    "AccountUser": obj(
        {
            "id": USER_ID,
            "username": text("登录名，保持注册时的大小写。"),
            "nickname": text("昵称。"),
            "avatarUrl": AVATAR,
            "preferredLanguage": LANGUAGE,
        },
        description="游戏看到的自己的账号。",
    ),
    "PublicProfile": obj({"id": USER_ID, "nickname": text("昵称。"), "avatarUrl": AVATAR}),
    "MailText": obj(
        {
            "subject": text("主题，单行。", minLength=1, maxLength=200),
            "body": text("正文，纯文本。", minLength=1, maxLength=4000),
        },
        additionalProperties=False,
    ),
    "ServiceSession": obj(
        {
            "user": ref("ServiceUser"),
            "accessToken": SESSION_TOKEN,
            "expiresIn": {"type": "integer", "enum": [TOKEN_TTL], "description": "有效秒数。"},
        }
    ),
    "IntrospectedSession": obj({"user": ref("ServiceUser"), "expiresAt": EXPIRES_AT}),
    "GameAccount": obj({"token": ACCOUNT_TOKEN, "expiresAt": EXPIRES_AT, "user": ref("AccountUser")}),
    "TokenResponse": obj(
        {
            "access_token": text("访问令牌。"),
            "token_type": text("令牌类型。", enum=["Bearer"]),
            "expires_in": {"type": "integer", "description": "访问令牌的有效秒数。"},
            "refresh_token": text("刷新令牌；每次刷新都会换新的，旧的随即作废。"),
            "scope": text("以空格分隔的 scope。"),
            "id_token": text("ID 令牌（JWT）；请求了 `openid` 时才有。"),
        },
        optional=("refresh_token", "id_token"),
    ),
    "OAuthError": obj(
        {"error": text("RFC 6749 的错误代码。"), "error_description": text("说明。")},
        optional=("error_description",),
    ),
}

SECURITY_SCHEMES = {
    "ServiceId": {
        "type": "apiKey",
        "in": "header",
        "name": "X-Service-ID",
        "description": "业务后端的 Application 的 client_id。",
    },
    "ServiceKey": {
        "type": "apiKey",
        "in": "header",
        "name": "X-Service-Key",
        "description": "同一个 Application 的 client secret；Application 必须是机密类型并且已启用。",
    },
    "GameAccount": {
        "type": "http",
        "scheme": "bearer",
        "description": "游戏账号令牌，由游戏的登录或浏览器授权换得。",
    },
    "AccessToken": {"type": "http", "scheme": "bearer", "description": "OIDC 访问令牌。"},
}

TAGS = [
    ("业务后端：游戏会话", "业务后端替游戏登录、验证和撤销游戏会话。"),
    ("业务后端：网站令牌", "业务后端验证和撤销它自己的 OIDC 令牌。"),
    ("业务后端：用户资料", "批量查询公开的昵称和头像。"),
    ("业务后端：通知邮件", "请账号中心给某个账号的邮箱发一封通知；调用方看不到地址。"),
    ("业务后端：外源账号", "把 OurTaiko 账号和调用方平台自己的账号绑定。答复使用 Envelope。"),
    ("游戏", "游戏本身调用：登录、浏览器授权、换取各业务服务的游戏会话。"),
    ("OAuth 2.0 与 OIDC", "网站登录：授权码 + PKCE。由 Django OAuth Toolkit 提供。"),
    ("运行状态", "存活与就绪检查，以及头像文件。"),
]

RATE_LIMITED = "`RATE_LIMITED`：尝试过多，按 `Retry-After` 等待。"

# What the decorators cannot know. Keys are the routes of config.urls without the leading slash.
#   request   schema of the JSON body (a route of either decorator always takes a JSON object)
#   answers   {status: (description, schema)} for the route's own successes
#   refusals  {status: description} for the route's own failures, added to the decorator's
#   bearer    True when the game account token is required, "optional" when it is only used
OPERATIONS = {
    "internal/v1/game/login": {
        "tag": "业务后端：游戏会话",
        "summary": "用登录名和密码为游戏签发本服务的会话",
        "request": obj(
            {
                "username": text("登录名，不分大小写。", maxLength=24),
                "password": text("密码。", minLength=1, maxLength=1024, format="password"),
            },
            additionalProperties=False,
        ),
        "answers": {200: ("会话已签发。", ref("ServiceSession"))},
        "refusals": {
            401: "`LOGIN_INVALID`：登录名或密码不正确，或登录状态在签发前改变。",
            429: RATE_LIMITED,
        },
    },
    "internal/v1/game/introspect": {
        "tag": "业务后端：游戏会话",
        "summary": "验证本服务的游戏会话",
        "request": obj({"accessToken": SESSION_TOKEN}, additionalProperties=False),
        "answers": {200: ("会话有效。", ref("IntrospectedSession"))},
        "refusals": {401: "`UNAUTHORIZED`：会话无效、已过期，或不是本服务的。"},
    },
    "internal/v1/game/revoke": {
        "tag": "业务后端：游戏会话",
        "summary": "撤销本服务的游戏会话",
        "description": "会话不存在时同样答复成功。",
        "request": obj({"accessToken": SESSION_TOKEN}, additionalProperties=False),
        "answers": {200: ("已撤销或本来就不存在。", OK)},
    },
    "internal/v1/users/lookup-by-id": {
        "tag": "业务后端：用户资料",
        "summary": "按账号 ID 批量查询公开资料",
        "description": "不存在或已停用的账号不出现在答复里；顺序不保证。",
        "request": obj(
            {"userIds": {"type": "array", "maxItems": 100, "items": USER_ID}}, additionalProperties=False
        ),
        "answers": {200: ("查到的账号。", obj({"users": {"type": "array", "items": ref("PublicProfile")}}))},
    },
    "internal/v1/users/lookup": {
        "tag": "业务后端：用户资料",
        "summary": "按账号 ID 批量查询公开资料（旧地址）",
        "description": "只为兼容保留，与 `/internal/v1/users/lookup-by-id` 完全相同；新的调用方用后者。",
        "deprecated": True,
        "same_as": "internal/v1/users/lookup-by-id",
    },
    "internal/v1/users/lookup-by-username": {
        "tag": "业务后端：用户资料",
        "summary": "按登录名批量查询公开资料",
        "description": "按整个登录名匹配，不分大小写；答复里的登录名保持注册时的写法。",
        "request": obj(
            {
                "usernames": {
                    "type": "array",
                    "maxItems": 100,
                    "items": text("登录名，1–24 个字符，不含空白。", pattern=r"^\S{1,24}$"),
                }
            },
            additionalProperties=False,
        ),
        "answers": {
            200: (
                "查到的账号。",
                obj(
                    {
                        "users": {
                            "type": "array",
                            "items": obj(
                                {
                                    "id": USER_ID,
                                    "username": text("登录名。"),
                                    "nickname": text("昵称。"),
                                    "avatarUrl": AVATAR,
                                }
                            ),
                        }
                    }
                ),
            )
        },
    },
    "internal/v1/users/search": {
        "tag": "业务后端：用户资料",
        "summary": "按昵称搜索账号 ID",
        "description": "昵称包含 `query`（不分大小写）的启用账号，按 ID 升序，一次至多 1000 个。",
        "request": obj(
            {
                "query": text("要找的文字。", minLength=1, maxLength=200),
                "after": text("上一页答复的 `next`；第一页不传或传空字符串。"),
            },
            optional=("after",),
            additionalProperties=False,
        ),
        "answers": {
            200: (
                "一页结果。",
                obj(
                    {
                        "userIds": {"type": "array", "maxItems": 1000, "items": USER_ID},
                        "next": text("还有下一页时是本页最后一个 ID，否则为空字符串。"),
                    }
                ),
            )
        },
    },
    "internal/v1/users/mail": {
        "tag": "业务后端：通知邮件",
        "summary": "给一个账号的已验证邮箱发一封纯文本通知",
        "description": "按账号的偏好语言选用 `texts` 里的文字，没有这种语言时用英文；偏好语言不是英文时，"
        "英文版附在后面。同一个应用用同一个 `id` 再次请求不会再发，照样答复成功，"
        "所以没有收到答复时可以放心重试。每个账号每小时至多 20 封。",
        "request": obj(
            {
                "id": text("调用方给这封邮件的 ID，90 天内不能换内容重用。", pattern="^[A-Za-z0-9_-]{1,64}$"),
                "userId": USER_ID,
                "texts": obj(
                    {code: ref("MailText") for code, _name in settings.LANGUAGES},
                    optional=[code for code, _name in settings.LANGUAGES if code != "en"],
                    description="各语言的文字，至少要有英文。",
                    additionalProperties=False,
                ),
            },
            additionalProperties=False,
        ),
        "answers": {200: ("邮件服务商已接受，或者这个 `id` 以前已经发过。", OK)},
        "refusals": {
            404: "`USER_NOT_FOUND`：账号不存在或已停用。",
            409: "`EMAIL_UNVERIFIED`：账号没有已验证的邮箱。",
            429: RATE_LIMITED,
            503: "`MAIL_UNAVAILABLE`：这次没有发出去，稍后用同一个 `id` 重试。",
        },
    },
    "internal/v1/web/introspect": {
        "tag": "业务后端：网站令牌",
        "summary": "验证发给本应用的 OIDC 访问令牌",
        "request": obj(
            {"accessToken": text("访问令牌。", minLength=1, maxLength=4096)}, additionalProperties=False
        ),
        "answers": {200: ("令牌有效。", ref("IntrospectedSession"))},
        "refusals": {401: "`UNAUTHORIZED`：令牌无效、已过期、不是发给本应用的，或没有 `openid`。"},
    },
    "internal/v1/web/revoke": {
        "tag": "业务后端：网站令牌",
        "summary": "撤销本应用的访问令牌和刷新令牌",
        "description": "网站登出时调用。访问令牌过期后仍然可以撤销；刷新令牌连同它的整个轮换链一起撤销。"
        "令牌不存在时同样答复成功。",
        "request": obj(
            {
                "accessToken": text("访问令牌。", maxLength=4096),
                "refreshToken": text("刷新令牌。", maxLength=4096),
            },
            optional=("accessToken", "refreshToken"),
            additionalProperties=False,
        ),
        "answers": {200: ("已撤销。", OK)},
    },
    "internal/v1/external/lookup": {
        "tag": "业务后端：外源账号",
        "summary": "查询一个刚在本应用登录过的账号的邮箱",
        "description": "只有已经和本应用绑定、或者此刻持有本应用有效访问令牌的账号查得到；"
        "不存在、已停用和无权查看是同一个答复。每次调用都记入审计。",
        "request": obj(
            {
                "id": USER_ID,
                "withExternalId": {
                    "type": "boolean",
                    "enum": [True],
                    "description": "传 true 时答复多一个 `externalId`。",
                },
            },
            optional=("withExternalId",),
            additionalProperties=False,
        ),
        "answers": {
            200: (
                "账号资料。",
                obj(
                    {
                        "id": USER_ID,
                        "nickname": text("昵称。"),
                        "email": text("已验证的邮箱。", format="email"),
                        "emailVerified": {"type": "boolean", "enum": [True]},
                        "externalId": text(
                            "已绑定的对方账号 ID，没有绑定时为 null；只在请求了 `withExternalId` 时出现。",
                            nullable=True,
                        ),
                    },
                    optional=("externalId",),
                ),
            )
        },
        "refusals": {
            404: "`NOT_FOUND`：账号不存在或无权查看。",
            409: "`EMAIL_UNVERIFIED`：账号的邮箱没有验证。",
            429: RATE_LIMITED,
        },
    },
    "internal/v1/external/link": {
        "tag": "业务后端：外源账号",
        "summary": "把一个账号和调用方平台的账号绑定",
        "description": "账号必须此刻持有本应用有效的访问令牌（刚通过 OIDC 登录）。"
        "重复提交同一对 ID 总是成功。绑定不能通过接口解除。每次调用都记入审计。",
        "request": obj(
            {"id": USER_ID, "externalId": text("调用方平台的账号 ID。", pattern="^[A-Za-z0-9_-]{1,64}$")},
            additionalProperties=False,
        ),
        "answers": {
            200: (
                "已绑定。",
                obj(
                    {
                        "id": USER_ID,
                        "externalId": text("调用方平台的账号 ID。"),
                        "linkedAt": text("绑定时间。", format="date-time"),
                    }
                ),
            )
        },
        "refusals": {
            404: "`NOT_FOUND`：账号不存在或没有刚登录过本应用。",
            409: "`ALREADY_LINKED`：任意一边已经绑定了别的账号。",
            429: RATE_LIMITED,
        },
    },
    "api/v1/game/account/login": {
        "tag": "游戏",
        "summary": "用登录名和密码登录游戏账号",
        "request": obj(
            {
                "username": text("登录名，不分大小写。", maxLength=24),
                "password": text("密码。", minLength=1, maxLength=1024, format="password"),
                "deviceName": text("设备名，显示在「登录设备」里；取前 80 个可见字符。"),
            },
            optional=("deviceName",),
            additionalProperties=False,
        ),
        "answers": {200: ("已登录。", ref("GameAccount"))},
        "refusals": {
            401: "`LOGIN_INVALID`：登录名或密码不正确，或登录状态在签发前改变。",
            403: "`GAME_DISABLED`：游戏登录暂不可用。",
            429: RATE_LIMITED,
        },
    },
    "api/v1/game/account/device": {
        "tag": "游戏",
        "summary": "发起浏览器授权登录",
        "description": "游戏让玩家在浏览器打开 `/game/authorize/?code=<userCode>` 确认，"
        "同时每 `interval` 秒用 `deviceCode` 轮询 `/api/v1/game/account/device/token`。"
        "网址可以再带 `&lang=`（`zh-Hans`、`en`、`ja`、`ko`）：没登录的玩家看到的登录、注册页用这种语言，"
        "新注册的账号也以它为偏好语言；已登录的仍按账号的偏好语言。",
        "request": obj({"deviceName": text("设备名；取前 80 个可见字符。")}, optional=("deviceName",)),
        "answers": {
            200: (
                "授权请求已建立。",
                obj(
                    {
                        "deviceCode": text("只有游戏持有的凭据，用来领取结果。", pattern=HEX64),
                        "userCode": text("给玩家核对的 8 位码。", pattern="^[A-HJ-NP-Z2-9]{8}$"),
                        "expiresIn": {"type": "integer", "enum": [300], "description": "有效秒数。"},
                        "interval": {"type": "integer", "enum": [5], "description": "轮询间隔秒数。"},
                    }
                ),
            )
        },
        "refusals": {403: "`GAME_DISABLED`：游戏登录暂不可用。", 429: RATE_LIMITED},
    },
    "api/v1/game/account/device/token": {
        "tag": "游戏",
        "summary": "轮询浏览器授权的结果",
        "description": "领取成功后这个授权请求随即作废。",
        "request": obj({"deviceCode": text("发起时得到的凭据。", pattern=HEX64)}),
        "answers": {
            200: ("玩家已确认，账号令牌已签发。", ref("GameAccount")),
            202: ("玩家还没有回答，继续轮询。", obj({"pending": {"type": "boolean", "enum": [True]}})),
        },
        "refusals": {
            403: "`DEVICE_DENIED`：玩家拒绝了。`AUTHORIZATION_INVALID`：确认之后账号的登录状态改变或游戏登录被停用。",
            410: "`DEVICE_EXPIRED`：授权请求不存在、已过期或已被领取。",
            429: "`SLOW_DOWN`：轮询太快，按 `Retry-After` 等待。",
        },
    },
    "api/v1/game/account/session": {
        "tag": "游戏",
        "summary": "读取当前游戏账号",
        "description": "每次使用把到期时间向后推（闲置 %d 天后失效）。" % settings.GAME_ACCOUNT_IDLE_DAYS,
        "bearer": True,
        "answers": {200: ("账号有效。", obj({"expiresAt": EXPIRES_AT, "user": ref("AccountUser")}))},
        "refusals": {401: "`UNAUTHORIZED`：没有令牌、令牌无效或已过期。"},
    },
    "api/v1/game/account/logout": {
        "tag": "游戏",
        "summary": "登出游戏账号",
        "description": "同时撤销用这个账号令牌换出的全部游戏会话。没有带令牌或令牌无效时同样答复成功。",
        "bearer": "optional",
        "request": obj({}),
        "answers": {200: ("已登出。", OK)},
    },
    "api/v1/game/tokens": {
        "tag": "游戏",
        "summary": "用游戏账号换取某个业务服务的游戏会话",
        "description": "答复与该服务自己的 `game/login` 相同；换出的会话随账号令牌一起失效。",
        "bearer": True,
        "request": obj(
            {"service": text("业务服务的 client_id。", minLength=1, maxLength=100)}, additionalProperties=False
        ),
        "answers": {200: ("会话已签发。", ref("ServiceSession"))},
        "refusals": {
            401: "`UNAUTHORIZED`：没有令牌、令牌无效或已过期。",
            403: "`SERVICE_FORBIDDEN`：该服务不接受游戏账号登录。",
        },
    },
}


def _json(schema):
    return {"content": {"application/json": {"schema": schema}}}


def _retry_after(status):
    if status != 429:
        return {}
    return {"headers": {"Retry-After": {"schema": {"type": "integer"}, "description": "等待的秒数。"}}}


def _decorated(route, meta, spec):
    """The operation of a route made by service_endpoint or game_endpoint."""
    service, external = meta["caller"] == "service", meta.get("external", False)
    takes_body = meta["method"] == "POST"
    refusals = {405: ["`METHOD_NOT_ALLOWED`：只接受 %s。" % meta["method"]]}
    refusals[403] = ["`ORIGIN_INVALID`：请求带了 `Origin`；此接口不供浏览器调用。"]
    if service:
        refusals[401] = ["`SERVICE_UNAUTHORIZED`：缺少业务服务凭证，或凭证无效、应用未启用。"]
        refusals[403].append("`SERVICE_FORBIDDEN`：应用没有此接口需要的权限。")
    if takes_body:
        refusals[415] = ["`CONTENT_TYPE_INVALID`：`Content-Type` 不是 `application/json`。"]
        refusals[400] = ["`REQUEST_INVALID`：请求体不是 JSON 对象，字段不符合要求，或超过 32 KiB。"]
    for status, described in spec.get("refusals", {}).items():
        refusals.setdefault(status, []).append(described)

    failure = ref("Envelope" if external else "Problem")
    responses = {}
    for status, (described, schema) in spec["answers"].items():
        if external:
            schema = {"allOf": [ref("Envelope"), obj({"data": schema})]}
        responses[str(status)] = {"description": described, **_json(schema)}
    for status in sorted(refusals):
        described = " ".join(refusals[status])
        responses[str(status)] = {"description": described, **_json(failure), **_retry_after(status)}

    description = spec.get("description", "")
    if service:
        field = ApplicationAccess._meta.get_field(meta["capability"])
        description += "\n\n需要应用权限「%s」（`%s`）。" % (field.verbose_name, meta["capability"])
        security = [{"ServiceId": [], "ServiceKey": []}]
    elif spec.get("bearer") == "optional":
        security = [{"GameAccount": []}, {}]
    else:
        security = [{"GameAccount": []}] if spec.get("bearer") else []

    operation = {
        "tags": [spec["tag"]],
        "summary": spec["summary"],
        "description": description.strip(),
        "security": security,
        "responses": responses,
    }
    if spec.get("deprecated"):
        operation["deprecated"] = True
    if takes_body:
        operation["requestBody"] = {"required": True, **_json(spec["request"])}
    return {meta["method"].lower(): operation}


def _form(schema):
    return {"required": True, "content": {"application/x-www-form-urlencoded": {"schema": schema}}}


def _query(name, description, required=True, **schema):
    return {
        "name": name,
        "in": "query",
        "required": required,
        "description": description,
        "schema": {"type": "string", **schema},
    }


def _path(name, description, pattern):
    return {
        "name": name,
        "in": "path",
        "required": True,
        "description": description,
        "schema": {"type": "string", "pattern": pattern},
    }


def _standard():
    """Routes no decorator of ours makes: Django OAuth Toolkit's, the checks and avatar files."""
    oauth, state = "OAuth 2.0 与 OIDC", "运行状态"
    oidc = settings.OAUTH2_PROVIDER
    scopes = " ".join(oidc["SCOPES"])
    discovery = {
        "get": {
            "tags": [oauth],
            "summary": "OIDC Discovery 文档",
            "description": "签发者是账号中心的根地址；客户端应当从这里读各端点的地址。",
            "security": [],
            "responses": {"200": {"description": "OpenID Provider 元数据。", **_json({"type": "object"})}},
        }
    }
    client = {
        "client_id": text("应用的 client_id。"),
        "client_secret": text("机密应用的 client secret；也可以用 HTTP Basic 传。", format="password"),
    }
    return {
        "o/authorize/": {
            "get": {
                "tags": [oauth],
                "summary": "授权端点（浏览器跳转）",
                "description": "只支持授权码流程，必须带 PKCE。没有登录的玩家先被带到登录页；"
                "第一次授权给应用时显示确认页。",
                "security": [],
                "parameters": [
                    _query("response_type", "只支持 `code`。", enum=["code"]),
                    _query("client_id", "应用的 client_id。"),
                    _query("redirect_uri", "登记过的回调地址，必须完全相同。", format="uri"),
                    _query("scope", "以空格分隔；可用的有 `%s`。" % scopes, required=False),
                    _query("state", "原样带回，用来防跨站请求。", required=False),
                    _query("nonce", "写进 ID 令牌，用来防重放。", required=False),
                    _query("code_challenge", "PKCE 的 challenge。"),
                    _query("code_challenge_method", "PKCE 的方法。", enum=["S256"]),
                ],
                "responses": {
                    "302": {
                        "description": "带着 `code` 和 `state` 回到 `redirect_uri`；出错时带 `error`。"
                        "没有登录时先跳到登录页。"
                    },
                    "400": {"description": "`client_id` 或 `redirect_uri` 不对，无法安全地跳回去。"},
                },
            }
        },
        "o/token/": {
            "post": {
                "tags": [oauth],
                "summary": "令牌端点",
                "description": "用授权码换令牌，或用刷新令牌换新的一组。访问令牌 %d 秒有效，"
                "授权码 %d 秒，刷新令牌 %d 天并且每次使用都轮换。"
                % (
                    oidc["ACCESS_TOKEN_EXPIRE_SECONDS"],
                    oidc["AUTHORIZATION_CODE_EXPIRE_SECONDS"],
                    oidc["REFRESH_TOKEN_EXPIRE_SECONDS"] // 86400,
                ),
                "security": [],
                "requestBody": _form(
                    obj(
                        {
                            "grant_type": text("授权方式。", enum=["authorization_code", "refresh_token"]),
                            "code": text("授权码；`authorization_code` 时必填。"),
                            "redirect_uri": text("和授权请求相同的回调地址；`authorization_code` 时必填。"),
                            "code_verifier": text("PKCE 的 verifier；`authorization_code` 时必填。"),
                            "refresh_token": text("刷新令牌；`refresh_token` 时必填。"),
                            **client,
                        },
                        optional=(
                            "code",
                            "redirect_uri",
                            "code_verifier",
                            "refresh_token",
                            "client_id",
                            "client_secret",
                        ),
                    )
                ),
                "responses": {
                    "200": {"description": "令牌。", **_json(ref("TokenResponse"))},
                    "400": {"description": "请求或授权无效，例如 `invalid_grant`。", **_json(ref("OAuthError"))},
                    "401": {"description": "`invalid_client`：应用凭证无效。", **_json(ref("OAuthError"))},
                },
            }
        },
        "o/revoke/": {
            "post": {
                "tags": [oauth],
                "summary": "撤销令牌（RFC 7009）",
                "security": [],
                "requestBody": _form(
                    obj(
                        {
                            "token": text("要撤销的访问令牌或刷新令牌。"),
                            "token_type_hint": text("令牌的种类。", enum=["access_token", "refresh_token"]),
                            **client,
                        },
                        optional=("token_type_hint", "client_id", "client_secret"),
                    )
                ),
                "responses": {
                    "200": {"description": "已撤销，或令牌本来就无效。"},
                    "400": {"description": "请求无效。", **_json(ref("OAuthError"))},
                    "401": {"description": "`invalid_client`：应用凭证无效。", **_json(ref("OAuthError"))},
                },
            }
        },
        "o/userinfo/": {
            "get": {
                "tags": [oauth],
                "summary": "读取当前账号的 OIDC 声明",
                "description": "没有值的可选声明（例如没有头像时的 `picture`）不出现。",
                "security": [{"AccessToken": []}],
                "responses": {
                    "200": {
                        "description": "声明。",
                        **_json(
                            obj(
                                {
                                    "sub": USER_ID,
                                    "nickname": text("昵称。"),
                                    "preferred_username": text("登录名。"),
                                    "locale": LANGUAGE,
                                    "picture": text("头像地址。", format="uri"),
                                },
                                optional=("nickname", "preferred_username", "locale", "picture"),
                            )
                        ),
                    },
                    "401": {"description": "访问令牌无效、已过期，或账号、应用已停用。"},
                },
            }
        },
        "o/.well-known/jwks.json": {
            "get": {
                "tags": [oauth],
                "summary": "验证 ID 令牌签名用的公钥",
                "security": [],
                "responses": {
                    "200": {
                        "description": "JSON Web Key Set。",
                        **_json(obj({"keys": {"type": "array", "items": {"type": "object"}}})),
                    }
                },
            }
        },
        "o/.well-known/openid-configuration": discovery,
        ".well-known/openid-configuration": discovery,
        "healthz": {
            "get": {
                "tags": [state],
                "summary": "进程是否在运行",
                "security": [],
                "responses": {"200": {"description": "在运行。", **_json(OK)}},
            }
        },
        "readyz": {
            "get": {
                "tags": [state],
                "summary": "是否连得上数据库",
                "security": [],
                "responses": {
                    "200": {"description": "可以接受请求。", **_json(OK)},
                    "503": {
                        "description": "数据库不可用。",
                        **_json(obj({"ok": {"type": "boolean", "enum": [False]}})),
                    },
                },
            }
        },
        "avatars/{user_id}/{digest}.webp": {
            "get": {
                "tags": [state],
                "summary": "头像文件",
                "description": "地址按内容命名：换头像就换地址，所以可以永久缓存。配置了头像 CDN 时改为跳转到 CDN。",
                "security": [],
                "parameters": [
                    _path("user_id", "账号 ID。", HEX32),
                    _path("digest", "头像内容的摘要。", "^[0-9a-f]+$"),
                ],
                "responses": {
                    "200": {"description": "WebP 图片。", "content": {"image/webp": {}}},
                    "302": {"description": "跳转到头像 CDN 上的同一个文件。"},
                    "404": {"description": "账号不存在、已停用，或这不是它现在的头像。"},
                    "503": {"description": "头像存储暂时读不到。"},
                },
            }
        },
    }


def _routes(patterns=None, prefix=""):
    """Every route of the URL configuration as (path with {parameters}, view)."""
    for entry in get_resolver().url_patterns if patterns is None else patterns:
        route = prefix + str(entry.pattern)
        if isinstance(entry, URLResolver):
            yield from _routes(entry.url_patterns, route)
        elif isinstance(entry, URLPattern):
            yield re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", route), entry.callback


def build():
    routes = dict(_routes())
    standard = _standard()
    described = set(OPERATIONS) | set(standard)
    missing = sorted(route for route, view in routes.items() if hasattr(view, "api") and route not in described)
    if missing:
        raise LookupError("accounts.openapi does not describe: " + ", ".join(missing))
    if described - set(routes):
        raise LookupError("accounts.openapi describes routes that do not exist: " + ", ".join(sorted(described - set(routes))))

    paths, names = {}, set()
    for route, view in routes.items():
        if route in OPERATIONS:
            spec = OPERATIONS[route]
            if "same_as" in spec:
                if view is not routes[spec["same_as"]]:
                    raise LookupError(route + " is not the view of " + spec["same_as"])
                spec = OPERATIONS[spec["same_as"]] | {k: v for k, v in spec.items() if k != "same_as"}
            item = _decorated(route, view.api, spec)
        elif route in standard:
            item = standard[route]
        else:
            continue
        handler = getattr(view, "view_class", view)
        name = handler.__module__.rsplit(".", 1)[-1] + "_" + handler.__name__
        if name in names:
            # One view at a second address.
            name += "_at_" + re.sub(r"\W+", "_", route).strip("_")
        names.add(name)
        paths["/" + route] = {method: {"operationId": name, **operation} for method, operation in item.items()}

    return {
        "openapi": "3.0.3",
        "info": {
            "title": "OurTaiko 账号中心接口",
            "version": VERSION,
            "description": "账号中心（OurTaikoSSO）给业务后端、游戏和网站用的接口。"
            "由 `python manage.py export_openapi` 从路由导出，不要手工修改。\n\n"
            "- `/internal/v1/`：业务后端调用，用 `X-Service-ID` 和 `X-Service-Key` 表明身份，不能带 `Origin`。\n"
            "- `/api/v1/game/`：游戏调用，不能带 `Origin`，答复从不缓存。\n"
            "- `/o/`：OIDC 授权码 + PKCE，网站登录用。\n\n"
            "除外源接口以外，失败答复都是 `{code, message}`；按 `code` 分支。",
        },
        "servers": [{"url": "https://sso.ourtaiko.org", "description": "正式环境"}],
        "tags": [{"name": name, "description": description} for name, description in TAGS],
        "paths": dict(sorted(paths.items())),
        "components": {"schemas": SCHEMAS, "securitySchemes": SECURITY_SCHEMES},
    }
