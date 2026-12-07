import hashlib
import hmac
from datetime import timedelta
from ipaddress import ip_address

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.utils import timezone

from .models import RateBucket


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


# Application pk -> (stored secret hash, SHA-256 of the key it was verified against).
_service_keys = {}


def service_key_valid(client, key):
    """Check a business backend's X-Service-Key against its Application's hashed secret.

    The secret is stored with the password hasher (PBKDF2, about 0.3 s of CPU), which every
    service call used to pay. Each process now pays it once per stored secret: the key that
    matched is remembered as a SHA-256 digest beside the hash it matched, so a later call is
    one digest and a constant-time compare. A stored hash admits only one key, so while it is
    unchanged any other key is refused without hashing; rotating the secret changes the stored
    hash and the next call verifies afresh. Service keys are long random strings, which is why
    a fast digest of them in memory is enough.
    """
    stored = client.client_secret
    known = _service_keys.get(client.pk)
    if known and known[0] == stored:
        return hmac.compare_digest(known[1], digest(key))
    if not check_password(key, stored):
        return False
    _service_keys[client.pk] = (stored, digest(key))
    return True


def forget_service_keys():
    _service_keys.clear()


def allow_attempt(key, limit=10, seconds=600):
    """Database-backed, atomic fixed window; store neither passwords nor raw addresses."""
    now = timezone.now()
    with transaction.atomic():
        bucket, _ = RateBucket.objects.get_or_create(
            key=digest(key),
            defaults={"expires_at": now + timedelta(seconds=seconds)},
        )
        bucket = RateBucket.objects.select_for_update().get(pk=bucket.pk)
        if bucket.expires_at <= now:
            bucket.count, bucket.expires_at = 0, now + timedelta(seconds=seconds)
        bucket.count = min(bucket.count + 1, limit + 1)
        bucket.save(update_fields=["count", "expires_at"])
        return bucket.count <= limit


def client_ip(request):
    """Use a single gateway-supplied address only when the connection came from a configured proxy."""
    remote = request.META.get("REMOTE_ADDR", "")
    try:
        peer = ip_address(remote)
    except ValueError:
        return "unknown"
    if any(peer in network for network in settings.TRUSTED_PROXY_CIDRS):
        forwarded = request.META.get("HTTP_X_REAL_IP", "").strip()
        if forwarded and "%" not in forwarded:
            try:
                return str(ip_address(forwarded))
            except ValueError:
                pass
    return str(peer)


def login_allowed(request, username):
    ip_ok = allow_attempt("login-ip:" + client_ip(request), 60)
    # One count for a login name however it is capitalised, as it is one account.
    user_ok = allow_attempt("login-user:" + username[:100].lower(), 15)
    return ip_ok and user_ok


def revoke_user_tokens(user):
    from oauth2_provider.models import AccessToken, Grant, IDToken, RefreshToken

    from .models import GameAccount, GameAuthorization, GameSession

    GameAccount.objects.filter(user=user).delete()
    GameAuthorization.objects.filter(user=user).delete()
    GameSession.objects.filter(user=user).delete()
    RefreshToken.objects.filter(user=user).delete()
    AccessToken.objects.filter(user=user).delete()
    IDToken.objects.filter(user=user).delete()
    Grant.objects.filter(user=user).delete()
