"""Bind a bilibili account by a code in its public signature.

bilibili's own OAuth is closed to us (no individual developers, and it gives an app-scoped openid
rather than the UID), so the person proves control instead: they name a UID, the account center
shows a one-time code, they put it in that account's signature, and the account center reads the
public card of the UID to find it. Nothing here signs anyone in, and a binding never replaces the
OurTaiko session.

The card is read from an interface bilibili does not document for third parties. It may refuse or
change at any time, so every failure to read is reported as "try again later" and the feature
stays behind BILIBILI_LINK_ENABLED.
"""

import re
import secrets
import time

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .models import SocialAccount, User
from .security import allow_attempt

CARD_URL = "https://api.bilibili.com/x/web-interface/card"
# bilibili answers an HTML error page to clients that name no program of their own.
USER_AGENT = "OurTaikoSSO/1.0 (+https://sso.ourtaiko.org)"
SESSION_KEY = "bilibili_link"
CODE_SECONDS = 900
MAX_CHECKS = 10
CODE_PREFIX = "OurTaiko-"
# No 0/O or 1/I/L: the code is retyped by hand on a phone.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_UID = re.compile(r"(?:https?://)?space\.bilibili\.com/(\d+)(?:[/?#].*)?\Z|(?:uid[:：]?\s*)?(\d+)\Z", re.I)
_MAX_UID = 2**63 - 1


class CardMissing(LookupError):
    """bilibili knows no account of this UID."""


class CardUnavailable(RuntimeError):
    """The card could not be read; says nothing about the account."""


def parse_uid(text):
    """Return the canonical decimal UID named by a UID or a space address, or None."""
    match = _UID.match(text.strip())
    if not match:
        return None
    digits = (match.group(1) or match.group(2)).lstrip("0")
    if not digits or len(digits) > 19 or int(digits) > _MAX_UID:
        return None
    return digits


def read_card(uid):
    """Return (name, signature) of a bilibili account as anyone can see them."""
    try:
        response = requests.get(
            CARD_URL,
            params={"mid": uid, "photo": "false"},
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=(3.05, 8),
            allow_redirects=False,
        )
        answer = response.json() if response.status_code == 200 else None
    except (requests.RequestException, ValueError) as error:
        raise CardUnavailable from error
    if not isinstance(answer, dict):
        raise CardUnavailable
    if answer.get("code") == -404:
        raise CardMissing
    card = (answer.get("data") or {}).get("card") if answer.get("code") == 0 else None
    if not isinstance(card, dict) or str(card.get("mid")) != uid:
        raise CardUnavailable
    name, sign = card.get("name"), card.get("sign")
    if not isinstance(name, str) or not isinstance(sign, str):
        raise CardUnavailable
    return name, sign


def _require_enabled():
    if not settings.BILIBILI_LINK_ENABLED:
        raise Http404


def _pending(request):
    """The code this browser is waiting on, if it is this account's and still valid."""
    pending = request.session.get(SESSION_KEY)
    if not pending:
        return None
    if pending.get("user") != request.user.pk or pending.get("expires", 0) <= time.time():
        del request.session[SESSION_KEY]
        return None
    return pending


def _page(request, *, error=None, status=200, uid=""):
    return render(
        request,
        "accounts/bilibili_link.html",
        {
            "active": "connections",
            "linked": SocialAccount.objects.filter(
                user=request.user, provider=SocialAccount.Provider.BILIBILI
            ).first(),
            "pending": _pending(request),
            "error": error,
            "uid": uid,
            "minutes": CODE_SECONDS // 60,
        },
        status=status,
    )


def _start(request):
    if SocialAccount.objects.filter(user=request.user, provider=SocialAccount.Provider.BILIBILI).exists():
        return _page(request, error=_("你已经绑定了哔哩哔哩账号，请先解除绑定。"), status=409)
    text = request.POST.get("uid", "")[:200]
    uid = parse_uid(text)
    if uid is None:
        return _page(request, error=_("请填写哔哩哔哩 UID 或个人空间地址。"), status=400, uid=text)
    if not allow_attempt("bilibili-link-start:" + request.user.pk, 10, 600):
        return _page(request, error=_("操作过于频繁，请稍后重试。"), status=429, uid=text)
    request.session[SESSION_KEY] = {
        "user": request.user.pk,
        "uid": uid,
        "code": CODE_PREFIX + "".join(secrets.choice(CODE_ALPHABET) for _index in range(8)),
        "expires": int(time.time()) + CODE_SECONDS,
        "checks": 0,
    }
    return redirect("bilibili-link")


def _verify(request):
    pending = _pending(request)
    if not pending:
        return _page(request, error=_("验证码已过期，请重新获取。"), status=400)
    pending["checks"] += 1
    request.session[SESSION_KEY] = pending
    if pending["checks"] > MAX_CHECKS:
        del request.session[SESSION_KEY]
        return _page(request, error=_("尝试次数过多，请重新获取验证码。"), status=429)
    if not allow_attempt("bilibili-link-verify:" + request.user.pk, 20, 600):
        return _page(request, error=_("操作过于频繁，请稍后重试。"), status=429)
    uid, provider = pending["uid"], SocialAccount.Provider.BILIBILI
    try:
        name, sign = read_card(uid)
    except CardMissing:
        del request.session[SESSION_KEY]
        return _page(request, error=_("没有找到这个哔哩哔哩账号，请核对 UID。"), status=400, uid=uid)
    except CardUnavailable:
        return _page(request, error=_("暂时无法读取哔哩哔哩资料，请稍后再试。"), status=503)
    if pending["code"] not in sign:
        return _page(
            request, error=_("签名里还没有找到验证码。保存签名后可能要等一会儿才生效，请稍后再试。"), status=400
        )
    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            # The unique constraints decide a race; this only spares the common case an error.
            if SocialAccount.objects.filter(Q(user=user) | Q(external_id=uid), provider=provider).exists():
                raise IntegrityError
            SocialAccount.objects.create(user=user, provider=provider, external_id=uid, display_name=name[:64])
    except IntegrityError:
        # Only shown to someone who has just proved control of the bilibili account.
        del request.session[SESSION_KEY]
        return _page(
            request, error=_("这个哔哩哔哩账号已绑定到另一个 OurTaiko 账号，请先在那个账号解除绑定。"), status=409
        )
    del request.session[SESSION_KEY]
    messages.success(request, _("哔哩哔哩账号已绑定，现在可以把签名改回去了。"))
    return redirect("connections")


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def link(request):
    _require_enabled()
    if request.method == "GET":
        return _page(request)
    action = request.POST.get("action")
    if action == "start":
        return _start(request)
    if action == "verify":
        return _verify(request)
    if action == "cancel":
        request.session.pop(SESSION_KEY, None)
        return redirect("bilibili-link")
    raise Http404


@never_cache
@login_required
@require_POST
def unlink(request):
    # Reachable with the feature off, so a binding can always be removed by its owner.
    removed, _rows = SocialAccount.objects.filter(
        user=request.user, provider=SocialAccount.Provider.BILIBILI
    ).delete()
    if removed:
        messages.success(request, _("哔哩哔哩账号已解除绑定。"))
    return redirect("connections")
