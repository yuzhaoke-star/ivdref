"""
pytest 的共享配置（对 tests/ 下所有测试生效）。

★ conftest.py 是什么？
--------------------
pytest 启动时会自动寻找并加载名为 conftest.py 的文件，**不需要你 import 它**。
放在里面的 @pytest.fixture 函数成了"夹具"（fixture）——
测试函数只要在参数里写上同名参数，pytest 就会自动把它准备好传进来。

★ 这个文件里为什么只有一个小工具，没有数据库夹具？
--------------------------------------------------
因为**夹具的作用范围是它所在的目录及其子目录**：

    tests/conftest.py             → 对 tests/ 下所有测试生效
    tests/integration/conftest.py → 只对 tests/integration/ 下生效

单元测试（tests/test_stock_engine.py 等）**不应该碰数据库**——
它们只测纯规则，毫秒级跑完，机器上没装数据库也能跑。
所以数据库相关的夹具全部放在 tests/integration/conftest.py，
这样单元测试保持"零依赖"，集成测试才连真库。

这个分层很重要：如果你把数据库夹具放在这里，
54 个单元测试会每个都去重置一次数据库——
慢，而且违背了"单元测试不依赖外部资源"的原则。
"""

from __future__ import annotations

from pathlib import Path

# 项目根目录（tests 的上一级）。用绝对路径，避免"在哪个目录敲 pytest"影响结果。
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def auth(token: str) -> dict:
    """把令牌变成请求头。测试里写 headers=auth(tokens["operator"])。

    ★ 为什么单独抽一个小函数？
    因为 "Authorization: Bearer xxx" 这个格式到处都要写，
    抽出来以后改格式只改一处，也不会写错。
    """
    return {"Authorization": f"Bearer {token}"}
