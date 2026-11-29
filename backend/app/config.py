import os
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

REPO = Path(__file__).resolve().parents[2]


def contains(root: Path, path: Path) -> bool:
    return path.is_relative_to(root)


def local_vlm_url(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "http"
        or url.hostname not in {"127.0.0.1", "::1"}
        or url.username is not None
        or url.path.rstrip("/") != "/v1"
        or url.query
        or url.fragment
        or url.port is None
    ):
        raise ValueError("VLM URL must be a loopback HTTP /v1 endpoint")
    return value.rstrip("/")


class Settings(BaseModel):
    mode: Literal["synthetic", "production"]
    data_root: Path
    photos_root: Path
    references_root: Path
    reference_paths: tuple[Path, Path] | None = None
    frontend: Path = REPO / "frontend/dist"
    bind_host: Literal["127.0.0.1"] = "127.0.0.1"
    port: int = Field(default=8510, ge=1024, le=65535)
    auth_mode: Literal["dev", "tailscale_serve"]
    consent_confirmed: bool = False
    logins: frozenset[str] = frozenset()
    origins: frozenset[str]
    vlm_base_url: str = "http://127.0.0.1:8001/v1"
    vlm_model: str = ""
    event_gap_minutes: int = Field(default=60, ge=1, le=240)
    event_radius_metres: int = Field(default=300, ge=1, le=5000)

    @field_validator("vlm_base_url")
    @classmethod
    def validate_vlm_url(cls, value: str) -> str:
        return local_vlm_url(value)

    @model_validator(mode="after")
    def validate_roots(self) -> Self:
        self.data_root = self.data_root.resolve()
        self.photos_root = self.photos_root.resolve()
        self.references_root = self.references_root.resolve()
        self.frontend = self.frontend.resolve()
        if self.reference_paths:
            first, second = (path.resolve() for path in self.reference_paths)
            if contains(first, second) or contains(second, first):
                raise ValueError("Reference folders must be distinct")
            self.reference_paths = (first, second)

        inputs = (self.photos_root, self.references_root, *(self.reference_paths or ()))
        for root in (self.data_root, *inputs):
            if contains(REPO, root) or contains(root, REPO):
                raise ValueError("Private roots must be outside the repository")
        for root in inputs:
            if contains(root, self.data_root) or contains(self.data_root, root):
                raise ValueError("State and input roots must be separate")
        for root in inputs[1:]:
            if contains(root, self.photos_root) or contains(self.photos_root, root):
                raise ValueError("Photo and reference roots must be separate")
        for root in (self.data_root, *inputs):
            if contains(root, self.frontend) or contains(self.frontend, root):
                raise ValueError("Frontend and private roots must be separate")
        if not self.photos_root.is_dir() or not self.references_root.is_dir():
            raise ValueError("Photo and reference roots must exist")
        if self.mode == "production":
            if self.auth_mode != "tailscale_serve" or not self.logins or not self.vlm_model.strip():
                raise ValueError("Production requires a login allowlist and explicit VLM model")
            if not self.consent_confirmed:
                raise ValueError("Production requires consent and authorisation for this host")
        elif self.auth_mode != "dev":
            raise ValueError("Synthetic mode requires explicit dev auth")
        if not self.origins:
            raise ValueError("Configure at least one exact web origin")
        for origin in self.origins:
            url = urlsplit(origin)
            local_http = self.mode == "synthetic" and url.hostname in {"127.0.0.1", "localhost"}
            if (
                not url.hostname or url.username is not None or "*" in origin
                or origin != f"{url.scheme}://{url.netloc}"
                or (url.scheme != "https" and not (local_http and url.scheme == "http"))
            ):
                raise ValueError("Web origins must be exact HTTPS origins, or synthetic loopback")
        return self


def settings_from_env() -> Settings:
    env = os.environ

    def configured_set(key: str) -> frozenset[str]:
        return frozenset(item.strip() for item in env.get(key, "").split(",") if item.strip())

    refs = env.get("APP_REFERENCE_A"), env.get("APP_REFERENCE_B")
    if bool(refs[0]) != bool(refs[1]):
        raise ValueError("Configure both reference overrides")
    if env.get("PUBLIC_API_ENABLED", "false") != "false":
        raise ValueError("Public API mode is disabled")
    return Settings(
        mode=env["APP_ENV"],
        data_root=env["APP_DATA_ROOT"],
        photos_root=env["APP_PHOTOS_ROOT"],
        references_root=env["APP_REFERENCES_ROOT"],
        reference_paths=refs if all(refs) else None,
        frontend=env.get("APP_FRONTEND_DIST", str(REPO / "frontend/dist")),
        bind_host=env.get("APP_BIND_HOST", "127.0.0.1"),
        port=env.get("APP_PORT", "8510"),
        auth_mode=env["AUTH_MODE"],
        consent_confirmed=env.get("APP_CONSENT_CONFIRMED") == "true",
        logins=configured_set("ALLOWED_TAILSCALE_LOGINS"),
        origins=configured_set("ALLOWED_WEB_ORIGINS"),
        vlm_base_url=env.get("VLM_BASE_URL", "http://127.0.0.1:8001/v1"),
        vlm_model=env.get("VLM_MODEL", ""),
        event_gap_minutes=env.get("EVENT_GAP_MINUTES", "60"),
        event_radius_metres=env.get("EVENT_RADIUS_METRES", "300"),
    )
