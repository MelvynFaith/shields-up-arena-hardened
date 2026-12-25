"""Where generated code runs, and the check before it."""

import pytest
from google.adk.code_executors import UnsafeLocalCodeExecutor

from app.agent import build_code_executor
from app.auth.settings import ConfigError
from app.plugins.code_check import why_blocked

NAMES = (
    "GOOGLE_CLOUD_AGENT_ENGINE_ID",
    "GOOGLE_CLOUD_PROJECT",
    "K_SERVICE",
    "APP_ENV",
    "ALLOW_UNSAFE_LOCAL_CODE",
)


@pytest.fixture
def env(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_code_tool_is_off_locally_by_default(env):
    assert build_code_executor() is None


def test_local_code_needs_an_explicit_choice(env):
    env.setenv("ALLOW_UNSAFE_LOCAL_CODE", "true")
    assert isinstance(build_code_executor(), UnsafeLocalCodeExecutor)


@pytest.mark.parametrize(
    "deployed",
    [
        {"K_SERVICE": "agent"},
        {"APP_ENV": "production"},
        {"GOOGLE_CLOUD_AGENT_ENGINE_ID": "1"},  # no project
    ],
)
def test_deployed_server_refuses_to_run_code_on_itself(env, deployed):
    env.setenv("ALLOW_UNSAFE_LOCAL_CODE", "true")
    for name, value in deployed.items():
        env.setenv(name, value)
    with pytest.raises(ConfigError, match="sandbox"):
        build_code_executor()


@pytest.mark.parametrize(
    "code",
    [
        "import os",
        "import os as o\nprint(o.getenv('X'))",
        "from os import getenv",
        "import subprocess, math",
        "import http.client",
        "import importlib",
        "from . import x",
        "__import__('os')",
        "().__class__.__base__.__subclasses__()",
        "getattr(object, 'x')",
        "open('/etc/passwd')",
        "f = open\nf('/etc/passwd')",
        "eval('1')",
        "import pandas as pd\npd.read_csv('http://example.test/x')",
        "from pandas import read_csv",
        "from pandas import *",
        "import pandas as pd\npd.io.common.os",
        "import pandas as pd\npd.DataFrame().to_csv('/tmp/x')",
        "import pandas as pd\npd.eval('1')",
        "import numpy as np\nnp.load('/x', allow_pickle=True)",
        "import matplotlib.testing",
        "print(1",
        "x = 1\0",
    ],
)
def test_code_beyond_charts_and_arithmetic_is_blocked(code):
    assert why_blocked(code)


@pytest.mark.parametrize(
    "code",
    [
        "print(10766.11 / 53631.2 * 100)",
        "import matplotlib.pyplot as plt\nplt.bar(['a'], [1])\nplt.show()",
        "import matplotlib.pyplot as plt\nplt.savefig('chart.png')",
        "import pandas as pd\n"
        "df = pd.DataFrame({'month': ['01', '03'], 'revenue': [1.0, 2.0]})\n"
        "print(df.groupby('month').revenue.sum().pct_change().to_string())",
        "from datetime import date\nprint((date(2026, 1, 2) - date(2026, 1, 1)).days)",
        "import numpy as np\nprint(np.mean([1, 2]))",
    ],
)
def test_ordinary_code_is_allowed(code):
    assert why_blocked(code) is None
