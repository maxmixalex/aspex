"""Canonical v2 plan and cross-language retained-tree digest contract."""

import ctypes
import hashlib
import struct
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from finalizer.inventory_plan import EOF_CLUSTER, Member, actions, decode, encode, inventory_digest
from finalizer.inventory_tree import (
    TREE_ROOT,
    ZERO_SLOT,
    TreeMember,
    directory_digest,
    tree_digest,
    validate_tree,
)
from migration.msc_v2_records import LFN_OFFSETS, RawSlot, lfn_checksum
from tests.test_catalog_control import ROOT
from tests.test_finalizer_inventory_plan import member
from tests.test_stock_tree import compile_command


def slot(short: bytes, index: int, token: int, cluster: int, *, directory: bool = False) -> RawSlot:
    raw = bytearray(32)
    raw[:11] = short
    raw[11] = 0x10 if directory else 0x20
    struct.pack_into("<H", raw, 26, cluster)
    struct.pack_into("<I", raw, 28, 0 if directory else 4)
    return RawSlot(index, 1, token, index * 32, bytes(raw))


def census(first: int, parent: int, token: int) -> tuple[RawSlot, ...]:
    a = slot(b".          ", 0, token, first, directory=True)
    b = slot(b"..         ", 1, token, parent, directory=True)
    return a, b, RawSlot(2, 1, token, 64, bytes(32))


def fixture() -> tuple[tuple[Member, ...], tuple[TreeMember, ...]]:
    root = Member(
        b"R\0O\0O\0T\0.\0D\0A\0T\0",
        4,
        (slot(b"ROOT    DAT", 2, 900, 2),),
        ((2, EOF_CLUSTER),),
        bytes([1]) * 32,
    )
    first, second = census(10, 0, 1000), census(11, 10, 1001)
    outer = Member(
        "RECYCLER".encode("utf-16le"),
        0,
        (slot(b"RECYCLER   ", 3, 901, 10, directory=True),),
        ((10, EOF_CLUSTER),),
        directory_digest(17818, 10, 0, first),
    )
    inner = Member(
        "SID_DIR".encode("utf-16le"),
        0,
        (slot(b"SID_DIR    ", 2, 902, 11, directory=True),),
        ((11, EOF_CLUSTER),),
        directory_digest(17818, 11, 10, second),
    )
    child = Member(
        "JWGKVSQ.VMX".encode("utf-16le"),
        4,
        (slot(b"JWGKVSQ VMX", 2, 903, 12),),
        ((12, EOF_CLUSTER),),
        bytes([4]) * 32,
    )
    return (root,), (
        TreeMember(TREE_ROOT, outer, *first[:2]),
        TreeMember(0, inner, *second[:2]),
        TreeMember(1, child),
    )


class InventoryTree(unittest.TestCase):
    def test_native_digest_exact_and_canonical_roundtrip(self) -> None:
        roots, tree = fixture()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source, binary = folder / "fixture.c", folder / "tree.so"
            source.write_text(
                "#define main original_fixture_main\n"
                f'#include "{ROOT / "finalizer/tests/stock_tree_test.c"}"\n'
                "#undef main\n"
                "int fixture_digest(uint8_t* out) { setup(); return ax_stock_tree_digest(&root, 1, tree, 3, &workspace, out); }\n"
            )
            command = compile_command(binary)
            command = [
                str(source) if arg == str(ROOT / "finalizer/tests/stock_tree_test.c") else arg
                for arg in command
                if not arg.startswith("-fsanitize=") and arg not in ("-no-pie", "-fno-pie")
            ]
            command += ["-shared", "-fPIC"]
            built = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            lib = ctypes.CDLL(str(binary))
            lib.fixture_digest.argtypes = [ctypes.c_void_p]
            output = ctypes.create_string_buffer(32)
            self.assertEqual(lib.fixture_digest(output), 0)
            self.assertEqual(output.raw, tree_digest(roots, tree))
        raw = encode(roots, tree=tree)
        self.assertEqual(raw[:8], b"AXFPLN02")
        self.assertEqual(decode(raw), (roots, tree))
        self.assertEqual(
            raw[32:64],
            hashlib.sha256(
                b"AXINV002" + inventory_digest(roots) + tree_digest(roots, tree)
            ).digest(),
        )
        offset = struct.unpack_from("<I", raw, 28)[0]
        self.assertEqual(offset, len(encode(roots)))
        self.assertEqual(struct.unpack_from("<4I", raw, offset), (3, 176, 0, 0))

    def test_no_tree_member_becomes_a_resource_action(self) -> None:
        roots, tree = fixture()
        resource = member("ASPEXUSB.DAT", b"ASPEXUSBDAT", 0)
        raw = bytearray(resource.slots[0].raw)
        struct.pack_into("<H", raw, 26, 30)
        resource = replace(
            resource,
            links=((30, EOF_CLUSTER),),
            slots=(replace(resource.slots[0], token_low=800, raw=bytes(raw)),),
        )
        roots = (resource, *roots)
        child = tree[2].member
        raw = bytearray(child.slots[0].raw)
        raw[:11] = b"ASPEXUSBDAT"
        child = replace(
            child,
            name="ASPEXUSB.DAT".encode("utf-16le"),
            slots=(replace(child.slots[0], raw=bytes(raw)),),
        )
        tree = (*tree[:2], replace(tree[2], member=child))
        (action,) = actions(roots, tree=tree)
        self.assertEqual(struct.unpack_from("<I", action, 16)[0], 0)
        self.assertEqual(action[128:160], inventory_digest(roots, tree=tree))
        self.assertEqual(action[160:192], inventory_digest(roots, frozenset({0}), tree=tree))
        self.assertEqual(
            inventory_digest(roots, frozenset({0}), tree=tree),
            hashlib.sha256(
                b"AXINV002" + inventory_digest(roots, frozenset({0})) + tree_digest(roots, tree)
            ).digest(),
        )

    def test_topology_alias_tokens_chains_and_binary_extent_rejections(self) -> None:
        roots, tree = fixture()
        cases = [
            (replace(tree[0], parent_index=0), *tree[1:]),
            (tree[0], replace(tree[1], parent_index=2), tree[2]),
            (*tree[:2], replace(tree[2], parent_index=TREE_ROOT)),
            (replace(tree[0], dot=replace(tree[0].dot, role=2)), *tree[1:]),
            (*tree[:2], replace(tree[2], dot=tree[0].dot)),
            (
                *tree[:2],
                replace(
                    tree[2],
                    member=replace(
                        tree[2].member,
                        slots=(replace(tree[2].member.slots[0], token_low=900, token_high=64),),
                    ),
                ),
            ),
        ]
        for changed in cases:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                validate_tree(roots, changed)
        bad = bytearray(tree[2].member.slots[0].raw)
        struct.pack_into("<H", bad, 26, 2)
        collision = replace(
            tree[2].member,
            links=((2, EOF_CLUSTER),),
            slots=(replace(tree[2].member.slots[0], raw=bytes(bad)),),
        )
        with self.assertRaises(ValueError):
            validate_tree(roots, (*tree[:2], replace(tree[2], member=collision)))
        raw = encode(roots, tree=tree)
        tail = struct.unpack_from("<I", raw, 28)[0]
        for offset in (
            8,
            12,
            28,
            32,
            64,
            64 + 12,
            tail,
            tail + 4,
            tail + 8,
            tail + 16,
            tail + 16 + 68,
            tail + 16 + 72,
            tail + 16 + 80 + 4,
        ):
            mutated = bytearray(raw)
            mutated[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                decode(bytes(mutated))
        for truncated in (raw[:-1], raw + b"\0", raw[:60]):
            with self.assertRaises(ValueError):
                decode(truncated)

    def test_legacy_bytes_unchanged(self) -> None:
        roots = (
            member("AX3MIG0.DAT", b"AX3MIG0 DAT", 0),
            member("KEEP.TXT", b"KEEP    TXT", 1),
            member("ASPEXUSB.DAT", b"ASPEXUSBDAT", 2),
        )
        raw = encode(roots)
        self.assertEqual(decode(raw), (roots, ()))
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "2d6ceb2492c8193a8b549c09fde5266ed3c26acee1959f0b2a6eaa0c22681dcd",
        )
        with self.assertRaises(ValueError):
            fixture()[1][0].member.validate()
        self.assertEqual(ZERO_SLOT.raw, bytes(32))

    def test_opaque_identity_and_scope_depth(self) -> None:
        roots, tree = fixture()
        lfn = bytearray(32)
        lfn[0], lfn[11], lfn[13] = 0x41, 15, lfn_checksum(roots[0].slots[0].raw)
        for at, unit in zip(LFN_OFFSETS, [ord("X"), 0xFFFF, 0, *([0xFFFF] * 10)], strict=True):
            struct.pack_into("<H", lfn, at, unit)
        opaque = replace(roots[0], slots=(*roots[0].slots, RawSlot(1, 2, 900, 32, bytes(lfn))))
        validate_tree((opaque,), tree)
        lfn[13] ^= 1
        with self.assertRaises(ValueError):
            validate_tree(
                (
                    replace(
                        opaque, slots=(opaque.slots[0], replace(opaque.slots[1], raw=bytes(lfn)))
                    ),
                ),
                tree,
            )
        alias = bytearray(tree[0].member.slots[0].raw)
        alias[:11] = b"ROOT    DAT"
        collision = replace(
            tree[0].member,
            name=roots[0].name,
            slots=(replace(tree[0].member.slots[0], raw=bytes(alias)),),
        )
        with self.assertRaises(ValueError):
            validate_tree(roots, (replace(tree[0], member=collision), *tree[1:]))
        nested = []
        for i in range(5):
            dots = census(30 + i, 29 + i if i else 0, 1500 + i)
            name = f"D{i}"
            m = Member(
                name.encode("utf-16le"),
                0,
                (
                    slot(
                        name.encode().ljust(11, b" "),
                        2 if i else 3,
                        1300 + i,
                        30 + i,
                        directory=True,
                    ),
                ),
                ((30 + i, EOF_CLUSTER),),
                directory_digest(17818, 30 + i, 29 + i if i else 0, dots),
            )
            nested.append(TreeMember(i - 1 if i else TREE_ROOT, m, *dots[:2]))
        validate_tree(roots, nested[:4])
        file = replace(tree[2], parent_index=3)
        validate_tree(roots, (*nested[:4], file))
        with self.assertRaises(ValueError):
            validate_tree(roots, nested)
