import re

import pytest

from pay_gap_reporter.pipeline import build_analysis
from pay_gap_reporter.synth import write_dataset

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def clean(text: str) -> str:
    """Strip ANSI codes and collapse whitespace so CLI assertions survive any terminal."""
    return re.sub(r"\s+", " ", ANSI.sub("", text)).strip()


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory):
    path = tmp_path_factory.mktemp("employer")
    write_dataset(path, seed=2026)
    return path


@pytest.fixture(scope="session")
def analysis(data_dir):
    return build_analysis(data_dir)


@pytest.fixture(scope="session")
def table(analysis):
    return analysis.table
