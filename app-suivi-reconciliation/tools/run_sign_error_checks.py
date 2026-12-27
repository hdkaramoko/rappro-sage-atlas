"""Checks/test isolés sur le PostgreSQL local existant, sans afficher ses secrets."""

import json
import os
from pathlib import Path
import subprocess
import sys

# PowerShell traite sinon les diagnostics normaux de Django comme NativeCommandError.
sys.stderr = sys.stdout

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT.parent))
baseline_mode = "--baseline" in sys.argv
if baseline_mode:
    if len(sys.argv) < 2 or sys.argv[1] != "test":
        raise SystemExit("--baseline est réservé aux tests")
    # Comparaison des échecs existants avec HEAD, sans remplacer les fichiers de travail.
    import importlib.abc
    import importlib.util
    sys.argv.remove("--baseline")
    baseline_modules = {"reconciliation." + name for name in (
        "business", "business_carry", "business_forms", "business_views", "models", "salary_assessment",
        "reexamination_resolution")}

    class BaselineLoader(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, fullname, path=None, target=None):
            if fullname in baseline_modules:
                return importlib.util.spec_from_loader(fullname, self)

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            relative = "app-suivi-reconciliation/" + module.__name__.replace(".", "/") + ".py"
            source = subprocess.check_output(["git", "show", "HEAD:" + relative], cwd=ROOT.parent)
            module.__file__ = str(ROOT.parent / relative)
            exec(compile(source, module.__file__, "exec"), module.__dict__)

    sys.meta_path.insert(0, BaselineLoader())
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
container = json.loads(subprocess.check_output(
    ["docker", "inspect", "equinoxe-local-postgres-1"], text=True))[0]
env = dict(item.split("=", 1) for item in container["Config"]["Env"] if "=" in item)
from django.conf import settings

settings.DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql", "HOST": "127.0.0.1", "PORT": "55432",
    "NAME": "postgres", "USER": env["POSTGRES_USER"], "PASSWORD": env["POSTGRES_PASSWORD"],
    "TEST": {"NAME": "test_equinoxe_sign_error_baseline" if baseline_mode else "test_equinoxe_sign_error_p0"},
}}
settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
settings.ALLOWED_HOSTS = ["testserver", "localhost"]
settings.LOGGING["loggers"]["imports_app.metrics"]["level"] = "WARNING"
if len(sys.argv) < 2 or sys.argv[1] not in {"test", "check", "makemigrations", "sqlmigrate"}:
    raise SystemExit("Commandes autorisées : test, check, makemigrations, sqlmigrate")
from django.core.management import execute_from_command_line

execute_from_command_line([str(ROOT / "manage.py"), *sys.argv[1:]])
