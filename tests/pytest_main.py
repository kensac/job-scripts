"""Run one test file under pytest as a Bazel test.

Bazel gives the file as the argument and says where to write the JUnit report
and which tests `--test_filter` selected. pytest's cache is off: a Bazel test
runs in a read-only tree, and its result is cached by Bazel instead.
"""

import os
import sys

import pytest

args = ["-p", "no:cacheprovider", "-q", *sys.argv[1:]]
if report := os.environ.get("XML_OUTPUT_FILE"):
    args.append(f"--junitxml={report}")
if selected := os.environ.get("TESTBRIDGE_TEST_ONLY"):
    args += ["-k", selected]
raise SystemExit(pytest.main(args))
