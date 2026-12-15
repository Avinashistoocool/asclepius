"""Fleet YAML loader and validator (schema: docs/software/SANJEEVANI.md §4)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

WALKSNAIL_HD_ON_HAND = 5
WALKSNAIL_CHANNELS = range(1, 9)
WALKSNAIL_NON_OVERLAPPING = {5: 8, 10: 5, 20: 3}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mission(_Strict):
    max_survivors: int = 10
    fence_margin_m: float = 3.5
    keepout_m: float = 8.0


OsKey = Literal["windows", "darwin", "linux"]


class Radio(_Strict):
    id: str
    port: Union[str, dict[OsKey, str]] = "auto"   # plain, per-OS map, or "auto" (needs usb_serial)
    usb_serial: Optional[str] = None               # USB serial number: found on any OS (common/serialports.py)
    baud: int = 57600

    @model_validator(mode="after")
    def _auto_needs_serial(self) -> "Radio":
        if self.port == "auto" and not self.usb_serial:
            raise ValueError(f"radio {self.id}: port 'auto' needs usb_serial")
        return self


class Gcs(_Strict):
    gpu: str = "cuda:0"
    radios: list[Radio] = Field(min_length=1)


class VideoBand(_Strict):
    band_mhz: Literal[5, 10, 20] = 10


class Bay(_Strict):
    servo: int
    pwm_hold: int
    pwm_release: int


class Video(_Strict):
    type: Literal["walksnail-hd", "analog", "none"]
    channel: Optional[int] = None
    capture: Optional[Union[str, int, dict[OsKey, Union[str, int]]]] = None   # per-OS map allowed
    delay_ms: Optional[float] = None


class Drone(_Strict):
    name: str
    sysid: int = Field(ge=1, le=254)
    radio: str
    role: Literal["scout", "deliverer", "hunter-dropper"]
    kits: int = Field(ge=0, le=2)
    bays: list[Bay]
    video: Video
    search: Optional[bool] = None

    @model_validator(mode="after")
    def _defaults(self) -> "Drone":
        if self.search is None:
            self.search = self.role in ("scout", "hunter-dropper")
        if len(self.bays) < self.kits:
            raise ValueError(f"{self.name}: {self.kits} kits but only {len(self.bays)} bays")
        if self.video.type != "none" and self.video.capture is None:
            raise ValueError(f"{self.name}: video.capture is required for {self.video.type}")
        return self


class Fleet(BaseModel):
    # Extra top-level keys are allowed: the presets define YAML anchors such as bay1/bay2.
    model_config = ConfigDict(extra="allow")

    preset: str
    mission: Mission = Mission()
    gcs: Gcs
    video: VideoBand = VideoBand()
    drones: list[Drone] = Field(min_length=2)

    warnings: list[str] = Field(default_factory=list, exclude=True)
    source_sha256: str = Field(default="", exclude=True)

    @field_validator("drones")
    @classmethod
    def _unique(cls, drones: list[Drone]) -> list[Drone]:
        sysids = [d.sysid for d in drones]
        if len(set(sysids)) != len(sysids):
            raise ValueError(f"duplicate sysid in {sysids}")
        names = [d.name for d in drones]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate drone name in {names}")
        caps = [str(d.video.capture) for d in drones if d.video.capture is not None]
        if len(set(caps)) != len(caps):
            raise ValueError("duplicate video.capture path")
        return drones

    @model_validator(mode="after")
    def _fleet_checks(self) -> "Fleet":
        radios = {r.id for r in self.gcs.radios}
        for d in self.drones:
            if d.radio not in radios:
                raise ValueError(f"{d.name}: radio {d.radio!r} not in gcs.radios")
            if d.video.type == "walksnail-hd" and d.video.channel not in WALKSNAIL_CHANNELS:
                raise ValueError(f"{d.name}: walksnail channel {d.video.channel} invalid")
        if not any(d.search for d in self.drones):
            raise ValueError("fleet has no searcher")
        w = self.warnings
        kits = sum(d.kits for d in self.drones)
        if kits < self.mission.max_survivors:
            w.append(f"total kits {kits} < max_survivors {self.mission.max_survivors}")
        hd = [d for d in self.drones if d.video.type == "walksnail-hd"]
        if len(hd) > WALKSNAIL_HD_ON_HAND:
            w.append(f"{len(hd)} walksnail-hd entries > {WALKSNAIL_HD_ON_HAND} pairs on hand")
        if len(hd) > WALKSNAIL_NON_OVERLAPPING[self.video.band_mhz]:
            w.append(f"{len(hd)} walksnail links may not fit at {self.video.band_mhz} MHz; bench test (§4.3)")
        return self

    @property
    def no_video(self) -> list[str]:
        return [d.name for d in self.drones if d.video.type == "none"]

    def by_sysid(self, sysid: int) -> Drone:
        for d in self.drones:
            if d.sysid == sysid:
                return d
        raise KeyError(sysid)

    def snapshot(self) -> dict:
        return self.model_dump(mode="json", exclude={"warnings", "source_sha256"})


class ConfigError(Exception):
    """The fleet YAML is missing or invalid: no restart can fix it, the operator must edit the file."""


def load_fleet(path: str | Path) -> Fleet:
    try:
        raw = Path(path).read_bytes()
        data = yaml.safe_load(raw)
        fleet = Fleet.model_validate(data)
    except OSError as exc:
        raise ConfigError(f"cannot read fleet file {path}: {exc}") from exc
    except (yaml.YAMLError, ValueError) as exc:  # pydantic ValidationError is a ValueError
        raise ConfigError(f"fleet file {path} is invalid: {exc}") from exc
    fleet.source_sha256 = hashlib.sha256(raw).hexdigest()
    for name in fleet.no_video:
        fleet.warnings.append(f"Rule 8.14 COMPLIANCE WARNING: {name} has video.type none")
    return fleet
