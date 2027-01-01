"""A game signed in to an account, the way a player does it."""

from django.test import Client


def sign_in_game(user, device="Desk PC"):
    """What the account center answers the game once its player confirmed in their browser:
    the account's token, its expiry and its user."""
    game, browser = Client(), Client()
    grant = game.post(
        "/api/v1/game/account/device", {"deviceName": device}, content_type="application/json"
    ).json()
    browser.force_login(user)
    browser.post("/game/authorize/", {"code": grant["userCode"], "confirm": "yes"})
    return game.post(
        "/api/v1/game/account/device/token", {"deviceCode": grant["deviceCode"]}, content_type="application/json"
    ).json()
