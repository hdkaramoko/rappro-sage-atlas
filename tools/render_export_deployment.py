"""Préparer des manifests concrets à relire ; aucune connexion ni commande distante."""

import argparse
import re
from pathlib import Path


def main(environment, image, output):
    expected = rf"ghcr\.io/hdkaramoko/rappro-sage-atlas:{environment}-([0-9a-f]{{7,40}})"
    match = re.fullmatch(expected, image)
    if not match:
        raise ValueError("Image attendue : ghcr.io/hdkaramoko/rappro-sage-atlas:ENV-SHA approuvée")
    output.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1] / "k8s" / environment
    old_image = f"ghcr.io/hdkaramoko/rappro-sage-atlas:{environment}-<sha>"
    for name in ("deployment.yaml", "exports-config.yaml", "exports-pvc.yaml", "ingress.yaml", "service.yaml"):
        text = (root / name).read_text("utf-8").replace(old_image, image)
        (output / name).write_text(text, encoding="utf-8")
    migrate = (root / "imports-migrate.yaml").read_text("utf-8").replace(old_image, image)
    job = f"rappro-exports-migrate-{environment}-{match[1][:10]}"
    migrate = migrate.replace(f"name: rappro-imports-migrate-{environment}", f"name: {job}", 1)
    migrate = migrate.replace("          env:\n", f"""          env:
            - name: DJANGO_SECRET_KEY
              valueFrom:
                secretKeyRef:
                  name: rappro-app-{environment}
                  key: DJANGO_SECRET_KEY
""")
    (output / "migrate.yaml").write_text(migrate, encoding="utf-8")
    print(f"Plan préparé dans {output} ; Job de migration : {job}. Aucun apply effectué.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("dev", "preprod", "prod"), required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    main(args.environment, args.image, args.output)
