import re
import secrets
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .api import problem
from .game_accounts import device_name, game_client, game_endpoint, issue_account
from .models import GameAuthorization, User
from .security import allow_attempt, client_ip, digest

# Where the page sends a player who has answered back to the game, on the device the game runs
# on (RFC 8252 section 7.1, the game's own identifier as the scheme). The game says how when it
# opens the page:
#
#   ?return=app      the page is in a window of the game's own that ends at this address (the
#                    system's sign-in window on iOS, a Custom Tab over the game on Android): the
#                    answer is a redirect to it;
#   ?return=browser  the page is in the player's browser, and the game has made the address open
#                    it (the URL protocol it registers on Windows): the answer is shown, and
#                    opens the address from there, since a browser left on the form by a redirect
#                    it cannot follow would show the player nothing.
#
# The address tells the game only that the player is back. Nothing is carried in it: the game
# still collects the account with the device code that it alone holds, so another application
# that claimed the address would learn nothing. A page opened any other way (a browser where
# nothing opens the address, the QR code read by a phone) stays on the answer.
GAME_RETURN_SCHEME = "org.ourtaiko.play"
GAME_RETURN = GAME_RETURN_SCHEME + ":/login"


class GameReturn(HttpResponseRedirect):
    allowed_schemes = [GAME_RETURN_SCHEME]


@game_endpoint("POST")
def start(request, body):
    if game_client() is None:
        return problem(403, "GAME_DISABLED", "游戏登录暂不可用")
    if not allow_attempt("device-start:" + client_ip(request), 30):
        return problem(429, "RATE_LIMITED", "请稍后重试")
    secret = secrets.token_hex(32)
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    GameAuthorization.objects.create(
        device_hash=digest(secret), code_hash=digest(code), device_name=device_name(body.get("deviceName")),
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    return JsonResponse({"deviceCode": secret, "userCode": code, "expiresIn": 300, "interval": 5})


def in_the_games_language(view):
    """The game opens the page with its own language (?lang=en, ja or zh-Hans). A visitor who is
    not signed in continues in it, through the sign-in and sign-up pages this one sends them to,
    so a new account starts with it too. A signed-in player's page is in their account's."""

    @wraps(view)
    def wrapped(request):
        language = request.GET.get("lang", "").lower()
        if not request.user.is_authenticated and language in dict(settings.LANGUAGES):
            request.session["preferred_language"] = language
        return view(request)

    return wrapped


@never_cache
@in_the_games_language
@login_required
@require_http_methods(["GET", "POST"])
def approve(request):
    candidate = request.GET.get("code", "")
    returns = (request.POST if request.method == "POST" else request.GET).get("return")
    returns = returns if returns in ("app", "browser") else ""
    context = {"candidate": candidate if re.fullmatch("[A-Z2-9]{8}", candidate) else "", "returns": returns}
    if request.method == "GET" and context["candidate"]:
        # The link the game opened, or showed as a QR code, names the request: the player goes
        # straight to its confirmation, where the code is theirs to check against the game's
        # screen. Nothing is authorized by a GET. Past the quota of code look-ups the page
        # asks for the code, and the POST answers.
        if allow_attempt("device-approve:" + str(request.user.pk), 15):
            grant = GameAuthorization.objects.filter(
                code_hash=digest(candidate), expires_at__gt=timezone.now(), user__isnull=True, denied=False,
            ).first()
            if grant:
                context.update(code=candidate, device=grant.device_name)
            else:
                context["invalid"] = True
    if request.method == "POST":
        if not allow_attempt("device-approve:" + str(request.user.pk), 15):
            return problem(429, "RATE_LIMITED", "请稍后重试")
        code = request.POST.get("code", "").strip().upper()
        pending = GameAuthorization.objects.filter(
            code_hash=digest(code), expires_at__gt=timezone.now(), user__isnull=True, denied=False,
        )
        if request.POST.get("confirm") == "no":
            context["denied" if pending.update(denied=True) else "invalid"] = True
        elif request.POST.get("confirm") == "yes" and game_client() and pending.update(
            user=request.user, auth_version=request.user.auth_version,
        ):
            context["complete"] = True
        elif grant := pending.first():
            context.update(code=code, device=grant.device_name)
        else:
            context["invalid"] = True
    answered = context.get("complete") or context.get("denied")
    if answered and returns == "app":
        return GameReturn(GAME_RETURN)
    if answered and returns == "browser":
        context["game"] = GAME_RETURN
    response = render(request, "accounts/game_authorize.html", context)
    if context.get("game"):
        # The browser asks the player whether to open the game; the page's button does it again.
        response["Refresh"] = "0; url=" + GAME_RETURN
    elif returns == "app":
        # Chromium applies form-action to where a form's POST is redirected to as well.
        response.form_action = GAME_RETURN_SCHEME + ":"
    return response


@game_endpoint("POST")
@transaction.atomic
def exchange(request, body):
    secret = body.get("deviceCode")
    if not isinstance(secret, str) or not re.fullmatch("[0-9a-f]{64}", secret):
        return problem(400, "REQUEST_INVALID", "设备凭据格式不正确")
    grants = GameAuthorization.objects.filter(pk=digest(secret))
    grant = grants.filter(expires_at__gt=timezone.now()).first()
    if not grant:
        return problem(410, "DEVICE_EXPIRED", "授权已失效")
    if grant.denied:
        return problem(403, "DEVICE_DENIED", "玩家已拒绝授权")
    if not allow_attempt("device-poll:" + grant.pk, 3, 10):
        response = problem(429, "SLOW_DOWN", "请稍后重试")
        response["Retry-After"] = "10"
        return response
    if not grant.user_id:
        return JsonResponse({"pending": True}, status=202)
    # Revocation also locks the account before removing its grants.
    user = User.objects.select_for_update().filter(pk=grant.user_id).first()
    grant = grants.select_for_update().filter(user_id=grant.user_id).first()
    if not grant or not user or grant.expires_at <= timezone.now():
        return problem(410, "DEVICE_EXPIRED", "授权已失效")
    client = game_client()
    if not client or not user.is_active or user.auth_version != grant.auth_version:
        grant.delete()
        return problem(403, "AUTHORIZATION_INVALID", "授权已失效")
    grant.delete()
    return issue_account(user, client, grant.device_name)
