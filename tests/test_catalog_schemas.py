"""镜像目录 / 资源规格 schema 与兼容性判断（搬自 test_runtime_catalog.py）。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.routers.catalog import image_runtime_compatible
from app.schemas import (
    ImageCreate,
    ImageVersionCreate,
    ResourceProfileCreate,
    ResourceProfileUpdate,
)


def test_image_runtime_compatible():
    assert image_runtime_compatible("docker", "docker") is True
    assert image_runtime_compatible("any", "docker") is True
    assert image_runtime_compatible("proxmox", "docker") is False
    assert image_runtime_compatible("", "docker") is False


def test_image_create_defaults():
    image = ImageCreate(name="Ubuntu 22.04 基础环境")
    assert image.runtime_type == "docker"
    assert image.base_os is None and image.desktop is None


def test_image_version_requires_image_ref():
    with pytest.raises(ValidationError):
        ImageVersionCreate(version="1.0.0", image_ref="")


def test_resource_profile_bounds():
    with pytest.raises(ValidationError):
        ResourceProfileCreate(name="too small", cpu=0, memory_mb=2048)
    with pytest.raises(ValidationError):
        ResourceProfileCreate(name="too big", cpu=32, memory_mb=2048)
    with pytest.raises(ValidationError):
        ResourceProfileCreate(name="too much memory", cpu=2, memory_mb=1024 * 64)
    profile = ResourceProfileCreate(name="标准", cpu=2, memory_mb=4096, is_default=True)
    assert profile.cpu == 2 and profile.memory_mb == 4096


def test_resource_profile_update_allows_partial():
    patch = ResourceProfileUpdate(cpu=4)
    assert patch.model_dump(exclude_unset=True) == {"cpu": 4}
