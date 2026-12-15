"""Fetch exact package versions from explicitly configured static channels."""

from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from ssl import create_default_context
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

import yaml
from pydantic import (
    AfterValidator,
    AnyUrl,
    ConfigDict,
    Field,
    UrlConstraints,
    model_validator,
)

from lx_dtypes.models.contracts.package_channel import (
    PACKAGE_CHANNEL_INDEX_FILENAME,
    PackageChannelIndex,
)
from lx_dtypes.models.model import FrozenContractModel
from lx_dtypes.packages import install_channel_package
from lx_dtypes.terminology.terminology_schemas import ImportTerminologyBundleResponse
from lx_dtypes.terminology.terminology_service import (
    TerminologyError,
    TerminologyService,
)

_MAX_INDEX_BYTES = 8 * 1024 * 1024


def _absolute_path(value: Path) -> Path:
    if not value.is_absolute():
        raise ValueError("channel paths must be absolute")
    return value


_AbsolutePath = Annotated[Path, Field(strict=False), AfterValidator(_absolute_path)]
_HttpsUrl = Annotated[
    AnyUrl, UrlConstraints(allowed_schemes=["https"], host_required=True)
]


class FilesystemPackageChannel(FrozenContractModel):
    kind: Literal["filesystem"]
    directory: _AbsolutePath

    def _read(self, resource: str, *, limit: int) -> bytes:
        with (self.directory / resource).open("rb") as stream:
            return stream.read(limit + 1)


class HttpsPackageChannel(FrozenContractModel):
    kind: Literal["https"]
    base_url: _HttpsUrl
    ca_file: _AbsolutePath | None = None
    client_cert_file: _AbsolutePath | None = None
    client_key_file: _AbsolutePath | None = None

    @model_validator(mode="after")
    def validate_connection_settings(self) -> Self:
        if any(
            value is not None
            for value in (
                self.base_url.username,
                self.base_url.password,
                self.base_url.query,
                self.base_url.fragment,
            )
        ):
            raise ValueError(
                "channel base URL cannot contain credentials, query or fragment"
            )
        if self.client_key_file is not None and self.client_cert_file is None:
            raise ValueError("client_key_file requires client_cert_file")
        return self

    def _read(self, resource: str, *, limit: int) -> bytes:
        base = urlsplit(str(self.base_url))
        context = create_default_context(cafile=self.ca_file)
        if self.client_cert_file is not None:
            context.load_cert_chain(self.client_cert_file, self.client_key_file)
        target = f"{base.path.rstrip('/')}/{resource}"
        with closing(
            HTTPSConnection(base.netloc, context=context, timeout=30)
        ) as connection:
            connection.request("GET", target, headers={"Accept-Encoding": "identity"})
            with connection.getresponse() as response:
                # Redirects could send the configured client certificate to a different host.
                if response.status != 200:
                    raise ValueError(
                        f"Channel returned HTTP {response.status} for {resource}"
                    )
                return response.read(limit + 1)


class PackageChannelSources(FrozenContractModel):
    """Operator configuration keyed by the publisher's channel name."""

    model_config = ConfigDict(hide_input_in_errors=True)
    channels: dict[
        Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")],
        Annotated[
            FilesystemPackageChannel | HttpsPackageChannel, Field(discriminator="kind")
        ],
    ]

    @classmethod
    def from_yaml_file(cls, path: Path) -> Self:
        try:
            payload: object = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (UnicodeError, yaml.YAMLError) as exc:
            raise ValueError(
                "Package channel sources must be valid UTF-8 YAML"
            ) from exc
        return cls.model_validate(payload)

    def install(
        self, channel: str, name: str, version: str, *, service: TerminologyService
    ) -> ImportTerminologyBundleResponse:
        """Install a verified channel release into local storage for later resolution."""
        source = self.channels.get(channel)
        if source is None:
            raise ValueError(f"Package channel {channel!r} is not configured")
        try:
            raw = source._read(PACKAGE_CHANNEL_INDEX_FILENAME, limit=_MAX_INDEX_BYTES)
            if len(raw) > _MAX_INDEX_BYTES:
                raise ValueError("Package channel index exceeds the read limit")
            index = PackageChannelIndex.model_validate_json(raw)
            if index.channel != channel:
                raise ValueError(
                    f"Expected channel {channel!r}, received {index.channel!r}"
                )
            entry = index.entry(name, version)
            if entry.size > service.max_zip_bytes:
                raise TerminologyError(413, "Channel package exceeds the upload limit.")
            payload = source._read(entry.path, limit=entry.size)
        except HTTPException as exc:
            raise ValueError("Invalid HTTP response from package channel") from exc
        return install_channel_package(entry, payload, service=service)
