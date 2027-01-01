"""Wave 12/13 回归测试：发行基线与质量门禁

覆盖：
1. pyproject.toml 作为唯一依赖真源：Python 基线 >=3.12、关键依赖带上下界；
2. README 徽章与 pyproject 基线一致（不再宣称 Python 3.8+）；
3. pytest 配置已迁移到 pyproject，仓库根不再存在 pytest.ini；
4. uv.lock 存在且包含项目自身；
5. think.py make-crud 的 f-string 模板转义回归（此前会抛 NameError/F821）。
"""
import tomllib
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_pyproject() -> dict:
    with open(PROJECT_ROOT / "pyproject.toml", "rb") as f:
        return tomllib.load(f)


def test_pyproject_requires_python_is_312():
    data = _load_pyproject()
    assert data["project"]["requires-python"] == ">=3.12"


def test_core_dependencies_have_upper_bounds():
    """关键运行依赖必须同时声明显式下限与上限，防止上游跨版本破坏框架。"""
    deps = _load_pyproject()["project"]["dependencies"]
    must_bound = ["fastapi", "starlette", "sqlalchemy", "pydantic", "alembic", "uvicorn"]
    for name in must_bound:
        matched = [d for d in deps if d.lower().startswith(name.lower() + ">") or d.lower().startswith(name.lower() + "[")]
        assert matched, f"pyproject.toml 缺少依赖: {name}"
        spec = matched[0]
        assert ">=" in spec, f"{name} 缺少下限: {spec}"
        assert "<" in spec, f"{name} 缺少上限: {spec}"


def test_dev_extra_contains_quality_tools():
    extras = _load_pyproject()["project"]["optional-dependencies"]
    dev = " ".join(extras["dev"]).lower()
    for tool in ("pytest", "pytest-asyncio", "pytest-cov", "ruff", "mypy", "httpx"):
        assert tool in dev, f"dev extra 缺少 {tool}"


def test_pytest_config_lives_in_pyproject():
    data = _load_pyproject()
    assert "ini_options" in data["tool"]["pytest"]
    assert not (PROJECT_ROOT / "pytest.ini").exists(), "pytest.ini 会掩盖 pyproject 中的 pytest 配置"


def test_readme_badge_matches_python_baseline():
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "Python-3.12" in readme
    assert "Python-3.8" not in readme
    assert "FastAPI-0.170" in readme


def test_uv_lock_is_present_and_tracks_project():
    lock = PROJECT_ROOT / "uv.lock"
    assert lock.exists(), "缺少 uv.lock"
    content = lock.read_text(encoding="utf-8")
    assert 'name = "thinkpython"' in content
    assert "requires-python" in content


def test_requirements_files_do_not_claim_python_38():
    for name in ("requirements.txt", "requirements-dev.txt", "requirements-prod.txt"):
        text = (PROJECT_ROOT / name).read_text(encoding="utf-8")
        assert "3.8" not in text, f"{name} 仍残留 Python 3.8 声明"


def test_make_crud_service_template_is_compilable(tmp_path):
    """make-crud 生成的 Service 模板必须可被 compile。

    修复前：模板 f-string 里的字典推导式未转义，执行生成时会抛 NameError: name 'k' is not defined。
    """
    from think import MakeCrudCommand

    cmd = MakeCrudCommand()
    table_info = SimpleNamespace(name="demo_items")
    cmd._generate_service(
        service_dir=tmp_path,
        service_name="DemoItemService",
        class_name="DemoItem",
        model_name="DemoItemModel",
        module="single",
        table_info=table_info,
    )
    generated = tmp_path / "demo_items_service.py"
    assert generated.exists()
    content = generated.read_text(encoding="utf-8")
    compile(content, str(generated), "exec")
    # 模板转义后，生成代码中应出现正常的字典推导式
    assert "for k, v in item.__dict__.items()" in content


def test_cli_entry_point_declared():
    scripts = _load_pyproject()["project"]["scripts"]
    assert scripts.get("thinkpython") == "think:main"
