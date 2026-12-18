# Correctif de démarrage Export — Onyxia DEV

Corrections préparées dans le dépôt et vérifiées sous Linux. **Aucune commande
n'a été exécutée sur Onyxia ou Clever Cloud.** Aucune migration supplémentaire.

## Causes et corrections

1. Les conteneurs `export-worker` et `export-purger` reprenaient la liste
   `matching-environment`, dont `FILE_UPLOAD_TEMP_DIR=/var/lib/rappro/imports/tmp`,
   alors qu'ils ne montent pas le volume d'import. Django contrôle ce chemin
   avant d'entrer dans les commandes : `files.E001` arrête donc aussi le purger
   avant sa boucle de retry. Cette même erreur a été reproduite pour les deux
   commandes sous Linux ; les logs du purger distant n'ont pas été consultés.
2. DEV, PREPROD et PROD disposent maintenant d'un environnement d'export
   distinct : `FILE_UPLOAD_TEMP_DIR` et `TMPDIR` pointent vers
   `/var/lib/rappro/export-tmp`, racine du volume déjà monté. Les références
   PostgreSQL et la clé applicative restent partagées par ancres YAML, sans
   duplication des secrets. Une variable explicite dans `env` prévaut sur
   `envFrom` : ajouter seulement une valeur au ConfigMap n'aurait pas corrigé
   l'ancien héritage. Le web et `matching-worker` gardent leur temporaire d'import.
3. Le socket de contrôle Gunicorn utilise par défaut `$HOME/.gunicorn` si
   `XDG_RUNTIME_DIR` est absent. Avec `HOME=/` et UID 1000, sa création échoue.
   Le socket inutilisé est désactivé par `--no-control-socket` dans les trois
   manifests, le CMD Docker et le modèle Clever Cloud. Aucun changement de
   droits sur `/`, de `HOME`, de nombre de workers ou de timeout.
   [Référence Gunicorn](https://gunicorn.org/reference/settings/#control-socket).
4. Clever Cloud utilise `sh clevercloud/export-process.sh` pour le worker
   d'export et le cron de purge. Le wrapper crée et vérifie le temporaire avant
   uv/Django, puis définit les deux variables uniquement dans ces processus.
   La commande et l'environnement de l'import restent inchangés.

Fichiers concernés : `k8s/{dev,preprod,prod}/deployment.yaml`, `dockerfile`,
`clevercloud/{export-process.sh,exports.env.example,cron.json}`, procédure
Clever Cloud du lot C et outils de vérification. `.gitattributes` impose LF
au nouveau wrapper pour les déploiements Linux depuis Windows. Ni les ConfigMaps de budgets,
les volumes, les ressources, le métier, les imports ou l'interface ne changent.

## Vérification ciblée

Image locale construite avec le Dockerfile et le verrou racine : **Python
3.12.16, Django 6.1.1, Gunicorn 26.2.0**. Contexte limité au code, sans bases
locales ni `.env`. PostgreSQL 18 jetable, Linux x86_64, UID/GID **1000:1000**,
`HOME=/`, répertoires préparés avec les droits du groupe comme pour le pod.

- Ancien chemin : `files.E001` reproduit sur `export_worker` et `purge_exports --loop`.
- Chemin corrigé : `check`, `export_worker --once` et `purge_exports` réussis,
  sans répertoire `/var/lib/rappro/imports/tmp` présent pour les exports.
- Purger en boucle : première purge effectivement exécutée, processus vivant,
  arrêt SIGTERM avec code de sortie 0.
- Ancien Gunicorn : `Permission denied: '/.gunicorn'` reproduit. Commande du
  manifeste corrigé : `/health/live/` répond **200**, sans cette erreur.
- Wrapper Clever Cloud : `check` et purge exécutés réellement via uv, même
  avec un ancien temporaire inexistant dans l'environnement parent.
- Cohérence des trois manifests et cron vérifiée, paramètres de dimensionnement
  inchangés ; Ruff et `git diff --check` réussis. Aucun test de volume relancé.

[Résultat Linux détaillé](correctif_demarrage_export_linux_verification.json).
Le script reproductible est `tools/check_export_startup_linux.py` ; il exige
une base Docker synthétique et refuse un lancement hors de son contexte isolé.
Ces contrôles ne remplacent pas la lecture des logs et des permissions du volume
sur le pod réel après application.

## Application sur Onyxia DEV — par l'opérateur, après validation

Ce correctif Kubernetes est limité au Deployment. Il peut utiliser **l'image
DEV déjà déployée**, qui contient les commandes et supporte le flag Gunicorn :
aucune migration, création de PVC ou modification de ConfigMap n'est requise.
La modification du CMD Docker sera prise en compte aux builds ultérieurs.

Depuis la racine du dépôt, avec le bon contexte sélectionné :

```powershell
$namespace = 'user-hdkaramoko'
$deployment = 'rappro-sage-atlas-dev'
kubectl config current-context
kubectl -n $namespace logs "deployment/$deployment" -c export-worker --previous --tail=60
kubectl -n $namespace logs "deployment/$deployment" -c export-purger --previous --tail=60
kubectl -n $namespace logs "deployment/$deployment" -c $deployment --tail=60
$image = kubectl -n $namespace get deployment $deployment -o 'jsonpath={.spec.template.spec.containers[0].image}'
$plan = ".work_app/export-startup-dev-$(Get-Date -Format yyyyMMddHHmmss)"
python tools/check_export_deployment.py
python tools/render_export_deployment.py --environment dev --image $image --output $plan
kubectl -n $namespace get deployment $deployment -o yaml | Set-Content -Encoding UTF8 "$plan/before.yaml"
kubectl -n $namespace diff -f "$plan/deployment.yaml"
```

Le script de rendu attend la convention d'image existante `dev-SHA`. Si le
tag réel ne la respecte pas, préparer et relire le Deployment avec cette image
réelle, sans lui substituer un tag inventé. Relire le diff, notamment les secrets
et les chemins. `kubectl diff` retourne 1 lorsqu'il existe des différences.

La stratégie `Recreate` existante redémarre tout le pod. Vérifier auparavant
qu'aucun import n'est en publication ; si l'interface est indisponible, utiliser
les logs du conteneur d'import ou sa commande `matching_job_status`.

**Après validation de l'application du correctif** :

```powershell
kubectl -n $namespace apply -f "$plan/deployment.yaml"
kubectl -n $namespace rollout status "deployment/$deployment" --timeout=300s
kubectl -n $namespace get pods -l "app=$deployment"
kubectl -n $namespace logs "deployment/$deployment" -c export-worker --tail=40
kubectl -n $namespace logs "deployment/$deployment" -c export-purger --tail=40
kubectl -n $namespace logs "deployment/$deployment" -c $deployment --tail=40
kubectl -n $namespace exec "deployment/$deployment" -c export-worker -- /app/.venv/bin/python /app/app-suivi-reconciliation/manage.py check
kubectl -n $namespace exec "deployment/$deployment" -c export-purger -- /app/.venv/bin/python /app/app-suivi-reconciliation/manage.py check
kubectl -n $namespace exec "deployment/$deployment" -c $deployment -- /app/.venv/bin/python /app/app-suivi-reconciliation/manage.py check
```

Attendre **4/4 Running** avec compteurs de redémarrage stables, absence de
`files.E001` et de l'erreur `/.gunicorn`, puis vérifier l'accès à l'application
et un petit export. En cas d'autre erreur du purger, conserver son log exact :
les erreurs de base, secrets ou permissions de PVC restent distinctes du défaut
de répertoire corrigé ici. Ne pas relancer une recette 300k pour ce contrôle de démarrage.
