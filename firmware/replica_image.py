"""Build complete system-drive images without authorizing or performing USB writes.

Only the supplied SB bytes are replaced. Each replica retains its own observed
suffix through the complete reviewed capacity. Growing into non-erased bytes
requires an explicit, hash-bound replacement of that exact growth range.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass

from firmware.compatibility import FirmwareIdentity, check
from firmware.delta_image import SECTOR_BYTES, sha
from tools.model_deploy_journal import TAGS, geometry

CAPACITY_BYTES = 3648 * SECTOR_BYTES


@dataclass(frozen=True)
class GrowthReplacement:
    start: int
    end: int
    before_sha256: str
    target_sha256: str


@dataclass(frozen=True)
class ReplicaImage:
    tag: int
    drive: int
    preimage_sha256: str
    image: bytes
    preserved_suffix_start: int
    preserved_suffix_sha256: str
    growth_replacement: GrowthReplacement | None

    def record(self) -> dict[str, object]:
        return {
            "tag": self.tag,
            "drive": self.drive,
            "capacity_bytes": len(self.image),
            "preimage_sha256": self.preimage_sha256,
            "image_sha256": sha(self.image),
            "preserved_suffix_start": self.preserved_suffix_start,
            "preserved_suffix_bytes": len(self.image) - self.preserved_suffix_start,
            "preserved_suffix_sha256": self.preserved_suffix_sha256,
            "growth_replacement": (
                asdict(self.growth_replacement) if self.growth_replacement is not None else None
            ),
        }


@dataclass(frozen=True)
class ReplicaPlan:
    base: FirmwareIdentity
    target: FirmwareIdentity
    logical_table_sha256: str
    replicas: tuple[ReplicaImage, ...]

    def record(self) -> dict[str, object]:
        return {
            "schema": "aspex.firmware.full-replica-plan.v1",
            "base": self.base,
            "target": self.target,
            "logical_table_sha256": self.logical_table_sha256,
            "sector_bytes": SECTOR_BYTES,
            "capacity_bytes": CAPACITY_BYTES,
            "replicas": [replica.record() for replica in self.replicas],
            "execution_requirement": (
                "erase selected registered system drive, verify complete blank capacity, "
                "program every sector in order, verify complete per-replica image"
            ),
            "physical_device_admission": False,
            "device_writes_performed": False,
        }


def _identities(base: bytes, target: bytes) -> tuple[FirmwareIdentity, FirmwareIdentity]:
    if not base or not target or max(len(base), len(target)) > CAPACITY_BYTES:
        raise ValueError("Complete SB inputs must fit the reviewed system-drive capacity")
    left, right = check(base), check(target)
    if (left["revision"], left["profile"], left["profile_sha256"]) != (
        right["revision"],
        right["profile"],
        right["profile_sha256"],
    ):
        raise ValueError("Different firmware identities")
    return left, right


def _compose(
    base: bytes,
    target: bytes,
    preimage: bytes,
    *,
    capacity_bytes: int,
    expected_preimage_sha256: str,
    growth_replacement: GrowthReplacement | None,
) -> bytes:
    if type(capacity_bytes) is not int or capacity_bytes != CAPACITY_BYTES:
        raise ValueError("Unknown system-drive capacity")
    if len(preimage) != capacity_bytes:
        raise ValueError("Complete replica preimage must match the actual capacity")
    if sha(preimage) != expected_preimage_sha256:
        raise ValueError("Replica preimage identity differs")
    if preimage[: len(base)] != base:
        raise ValueError("Replica does not contain the complete bound base SB")
    if growth_replacement is not None:
        replacement = growth_replacement
        if (
            len(target) <= len(base)
            or type(replacement.start) is not int
            or type(replacement.end) is not int
            or replacement.start != len(base)
            or replacement.end != len(target)
            or replacement.before_sha256 != sha(preimage[len(base) : len(target)])
            or replacement.target_sha256 != sha(target)
        ):
            raise ValueError(
                "Growth replacement must bind the exact range and both byte identities"
            )
    elif any(
        before != 0xFF and before != after
        for before, after in zip(
            preimage[len(base) : len(target)], target[len(base) :], strict=True
        )
    ):
        raise ValueError(
            "SB growth conflicts with preserved replica bytes; explicit replacement required"
        )
    return target + preimage[len(target) :]


def build_image(
    base: bytes,
    target: bytes,
    preimage: bytes,
    *,
    capacity_bytes: int,
    expected_preimage_sha256: str,
    growth_replacement: GrowthReplacement | None = None,
) -> bytes:
    """Return a complete image; no padding, file publication or device access."""
    _identities(base, target)
    return _compose(
        base,
        target,
        preimage,
        capacity_bytes=capacity_bytes,
        expected_preimage_sha256=expected_preimage_sha256,
        growth_replacement=growth_replacement,
    )


def plan(
    base: bytes,
    target: bytes,
    table: bytes,
    preimages: Mapping[int, bytes],
    *,
    sector_bytes: Mapping[int, int],
    expected_preimage_sha256: Mapping[int, str],
    growth_replacements: Mapping[int, GrowthReplacement] | None = None,
) -> ReplicaPlan:
    """Validate all three full preimages before returning any replacement plan."""
    left, right = _identities(base, target)
    if any(
        set(items) != set(TAGS) for items in (preimages, sector_bytes, expected_preimage_sha256)
    ):
        raise ValueError("All three exact replica inputs are required")
    replacements = {} if growth_replacements is None else growth_replacements
    if set(replacements) - set(TAGS):
        raise ValueError("Growth replacement names an unknown system tag")
    drives = geometry(table, CAPACITY_BYTES)
    # geometry() supplies the existing unique drive/type/tag checks. A complete
    # image additionally requires the reviewed exact capacity, not only a fit.
    for index in range(int.from_bytes(table[:2], "big")):
        entry = table[2 + 11 * index : 2 + 11 * (index + 1)]
        if entry[2] in TAGS and int.from_bytes(entry[3:], "big") != CAPACITY_BYTES:
            raise ValueError("Unknown system-drive capacity")
    replicas: list[ReplicaImage] = []
    for tag in TAGS:
        if type(sector_bytes[tag]) is not int or sector_bytes[tag] != SECTOR_BYTES:
            raise ValueError("Unsupported system-drive sector size")
        preimage = preimages[tag]
        replacement = replacements.get(tag)
        image = _compose(
            base,
            target,
            preimage,
            capacity_bytes=CAPACITY_BYTES,
            expected_preimage_sha256=expected_preimage_sha256[tag],
            growth_replacement=replacement,
        )
        replicas.append(
            ReplicaImage(
                tag,
                drives[tag],
                expected_preimage_sha256[tag],
                image,
                len(target),
                sha(preimage[len(target) :]),
                replacement,
            )
        )
    return ReplicaPlan(left, right, sha(table), tuple(replicas))
