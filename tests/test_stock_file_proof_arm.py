"""Run the real read-only reader fault fixture as ARM926 instructions."""

from pathlib import Path

from tests import test_stock_fs_borrow_arm as borrow_arm
from tests.test_catalog_control import ROOT


def compile_command(output: Path, compiler: str) -> list[str]:
    command = borrow_arm.compile_command(output, compiler)
    command.insert(
        command.index("-nostdlib"), str(ROOT / "finalizer/transaction/stock_file_proof.c")
    )
    command.insert(command.index("-o"), "-lgcc")
    return [
        part.replace(
            "finalizer/tests/stock_fs_borrow_test.c", "finalizer/tests/stock_file_proof_test.c"
        )
        for part in command
    ]


class StockFileProofARM(borrow_arm.StockFsBorrowARM):
    compile_command = staticmethod(compile_command)
    instruction_limit = 20_000_000
