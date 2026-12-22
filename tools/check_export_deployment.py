"""Vérification statique locale des trois déploiements, sans accès Kubernetes."""

import json
from pathlib import Path

import yaml


def main():
    for env in ("dev", "preprod", "prod"):
        root = Path("k8s") / env
        manifest = yaml.safe_load((root / "deployment.yaml").read_text("utf-8"))
        config = yaml.safe_load((root / "exports-config.yaml").read_text("utf-8"))
        pvc = yaml.safe_load((root / "exports-pvc.yaml").read_text("utf-8"))
        pod = manifest["spec"]["template"]["spec"]
        containers = {c["name"]: c for c in pod["containers"]}
        worker, purger = containers["export-worker"], containers["export-purger"]
        web = next(c for c in containers.values() if "gunicorn" in c["command"][0])
        assert manifest["spec"]["replicas"] == 1
        assert manifest["spec"]["strategy"]["type"] == "Recreate"
        assert worker["resources"]["requests"]["cpu"] == "1"
        assert worker["resources"]["limits"]["memory"] == "2Gi"
        assert worker["resources"]["limits"]["cpu"] == "2"
        assert worker["resources"]["requests"]["memory"] == "1Gi"
        assert "--loop" in purger["command"]
        assert "gthread" in web["command"]
        assert "--no-control-socket" in web["command"]
        assert len(containers) == 4
        for container in (web, worker, purger):
            mounts = {m["name"]: m["mountPath"] for m in container["volumeMounts"]}
            assert mounts["export-results"] == config["data"]["EXPORT_ROOT"]
            assert mounts["export-temp"] == config["data"]["EXPORT_TEMP_ROOT"]
            assert (
                container["envFrom"][0]["configMapRef"]["name"]
                == config["metadata"]["name"]
            )
        web_env = {e["name"]: e for e in web["env"]}
        for container in (worker, purger):
            effective = dict(config["data"])
            effective.update(
                {e["name"]: e["value"] for e in container["env"] if "value" in e}
            )
            assert effective["FILE_UPLOAD_TEMP_DIR"] == effective["EXPORT_TEMP_ROOT"]
            assert effective["TMPDIR"] == effective["EXPORT_TEMP_ROOT"]
            for entry in container["env"]:
                if "valueFrom" in entry or entry["name"].startswith("POSTGRESQL_"):
                    assert entry == web_env[entry["name"]]
        volumes = {v["name"]: v for v in pod["volumes"]}
        assert (
            volumes["export-results"]["persistentVolumeClaim"]["claimName"]
            == pvc["metadata"]["name"]
        )
        assert volumes["export-temp"]["emptyDir"]["sizeLimit"] == "15Gi"
        assert pvc["spec"]["accessModes"] == ["ReadWriteOnce"]
        assert pvc["spec"]["resources"]["requests"]["storage"] == "4Gi"
        assert config["data"]["EXPORT_MAX_BYTES"] == "700000000"
        assert config["data"]["EXPORT_MAX_ROWS"] == "1048575"
        assert config["data"]["EXPORT_STORAGE_BYTES"] == str(3 * 1024**3)
        assert config["data"]["EXPORT_MAX_SECONDS"] == "3600"
        assert config["data"]["EXPORT_PURGE_SECONDS"] == "900"
        imports = containers["matching-worker"]
        assert imports["resources"]["limits"] == {"cpu": "2", "memory": "8Gi"}
        assert imports["resources"]["requests"] == {"cpu": "500m", "memory": "2Gi"}
        assert "matching_worker" in imports["command"]
        assert {m["name"] for m in imports["volumeMounts"]} == {"matching-imports"}
        imports_env = {e["name"]: e.get("value") for e in imports["env"]}
        assert imports_env["FILE_UPLOAD_TEMP_DIR"] == "/var/lib/rappro/imports/tmp"
        assert web_env["FILE_UPLOAD_TEMP_DIR"]["value"] == "/var/lib/rappro/imports/tmp"
        print(f"{env}: manifests et séparation des ressources cohérents")
    cron = json.loads(Path("clevercloud/cron.json").read_text("utf-8"))
    assert len(cron) == 1 and cron[0].startswith("*/15 * * * * ")
    assert "/bin/bash -l -c" in cron[0] and "purge_exports" in cron[0]
    assert "sh clevercloud/export-process.sh" in cron[0]
    assert '${EQUINOXE_EXPORT_CRON_ENABLED:-1}' in cron[0]
    print("Clever Cloud: cron JSON valide, purge indépendante toutes les 15 minutes")


if __name__ == "__main__":
    main()
