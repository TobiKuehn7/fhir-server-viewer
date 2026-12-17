from fhirviewer.ui.auth import auth_config_problem, user_label

AUTH = {
    "redirect_uri": "http://localhost:8501/oauth2callback",
    "cookie_secret": "cookie-secret",
    "client_id": "fhir-server-viewer",
    "client_secret": "client-secret",
    "server_metadata_url": "https://keycloak.example.com/realms/test/.well-known/openid-configuration",
}


def test_auth_config_problem_accepts_complete_section():
    assert auth_config_problem(AUTH) is None


def test_auth_config_problem_requires_auth_section():
    assert "not configured" in auth_config_problem(None)


def test_auth_config_problem_reports_missing_fields():
    problem = auth_config_problem({"redirect_uri": AUTH["redirect_uri"]})

    assert "cookie_secret" in problem
    assert "client_id" in problem
    assert "client_secret" in problem
    assert "server_metadata_url" in problem


def test_user_label_prefers_name_then_email():
    assert user_label({"name": "Ada Lovelace", "email": "ada@example.com"}) == "Ada Lovelace"
    assert user_label({"email": "ada@example.com", "sub": "123"}) == "ada@example.com"
    assert user_label({}) == "Signed in"
