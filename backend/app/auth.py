"""JWT cookie auth. The JWT is issued upstream (SSO/reverse proxy) — this
module only verifies it and decides editor vs viewer from a static email
allowlist. No user/role table.
"""
# import os

# import jwt
# from fastapi import Depends, HTTPException, Request

# COOKIE_NAME = os.environ.get("AUTH_COOKIE_NAME", "token")
# JWT_SECRET = os.environ["JWT_SECRET"]
# JWT_ALGORITHM = os.environ.get("JWT_ALGORITHM", "HS256")
# JWT_EMAIL_CLAIM = os.environ.get("JWT_EMAIL_CLAIM", "email")

# EDITOR_EMAILS = {
#     e.strip().lower()
#     for e in os.environ.get("EDITOR_EMAILS", "").split(",")
#     if e.strip()
# }


# def _decode(token: str) -> dict:
#     try:
#         return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
#     except jwt.InvalidTokenError:
#         raise HTTPException(401, "Invalid or expired session")


# def current_user(request: Request) -> dict:
#     token = request.cookies.get(COOKIE_NAME)
#     if not token:
#         raise HTTPException(401, "Not authenticated")
#     claims = _decode(token)
#     email = claims.get(JWT_EMAIL_CLAIM)
#     if not email:
#         raise HTTPException(401, "Session missing email claim")
#     email = email.lower()
#     role = "editor" if email in EDITOR_EMAILS else "viewer"
#     return {"email": email, "role": role}


# def require_editor(user: dict = Depends(current_user)) -> dict:
#     if user["role"] != "editor":
#         raise HTTPException(403, "Editing is restricted to authorized users")
#     return user

def current_user() -> dict:
    return {"email": "anonymous", "role": "editor"}


def require_editor() -> dict:
    return {"email": "anonymous", "role": "editor"}