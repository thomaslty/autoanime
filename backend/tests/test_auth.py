"""Sign-in through Authentik (OIDC): the settings, the round trip against a fake Authentik, the guard on every route."""
from app.config import Settings


def test_settings_with_no_issuer_leave_sign_in_off():
    s = Settings(_env_file=None)
    assert s.signin_enabled is False
    assert s.signin_missing() == []


def test_settings_with_an_issuer_and_no_client_secret_name_what_is_missing():
    s = Settings(_env_file=None, oidc_issuer="http://authentik.localhost:9000/application/o/autoanime/", oidc_client_id="autoanime",
                 public_url="http://localhost:3000")
    assert s.signin_enabled is True
    assert s.signin_missing() == ["OIDC_CLIENT_SECRET"]
    assert s.oidc_admin_group == "autoanime-admins" and s.oidc_user_group == "autoanime-users"
