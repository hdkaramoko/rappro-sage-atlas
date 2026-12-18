# Procédure Onyxia — Export

Procédure préparée, non exécutée à distance. Les commandes de modification
ci-dessous sont à lancer uniquement après validation du plan, des quotas et de
la fenêtre de mise à jour. Aucun push ni provisionnement n'a été effectué.

## 1. Préparer le plan local

Depuis la racine du dépôt, PowerShell :

```powershell
$namespace = 'user-hdkaramoko'
$environment = 'dev' # Puis preprod et prod, après validation de chaque étape.
$releaseSha = '<SHA_APPROUVE_DE_L_IMAGE>'
$image = "ghcr.io/hdkaramoko/rappro-sage-atlas:${environment}-${releaseSha}"
$deployment = if ($environment -eq 'prod') { 'rappro-sage-atlas' } else { "rappro-sage-atlas-$environment" }
$plan = ".work_app/export-plan-$environment-$releaseSha"
python tools/check_export_deployment.py
python tools/render_export_deployment.py --environment $environment --image $image --output $plan
```

Le SHA doit désigner une image déjà construite depuis le code relu, comprenant
les lots A/B/B bis/C. Le script refuse les placeholders et ne fait aucun `apply`.
Relire les six YAML produits, notamment les références aux secrets et volumes.
Ne pas pousser une branche liée à un déploiement automatique pour créer ce plan.

## 2. Vérifier les préconditions de la plateforme

Commandes de lecture, dans le contexte Onyxia explicitement choisi :

```powershell
kubectl config current-context
kubectl -n $namespace get resourcequota,limitrange
kubectl -n $namespace describe resourcequota
kubectl get storageclass
kubectl -n $namespace get pvc "rappro-imports-$environment" -o wide
kubectl -n $namespace get deployment $deployment -o wide
kubectl -n $namespace get pods -l "app=$deployment" -o wide
```

Si la lecture des nœuds ou des classes de stockage est interdite, faire confirmer
leur capacité et leur comportement par l'administrateur du cluster.

Pour chaque environnement, il faut en supplément : réservation **1,1 CPU,
1 Gio + 128 Mio RAM**, limites **2,5 CPU et 2,5 Gio RAM**, réservation de
stockage éphémère **16 Gio** pour les 15 Gio de fabrication et les marges de
logs, limite éphémère 17 Gio ; PVC résultats **4 Gio physiques** pour un quota
applicatif inchangé de 3 Gio. Sur les trois environnements : 12 Gio de nouveaux
PVC et 48 Gio de réservations éphémères si les trois pods sont présents.

Confirmer aussi les quotas `requests.cpu`, `limits.cpu`, mémoire, stockage
éphémère, nombre de PVC et stockage de la StorageClass. Un `emptyDir.sizeLimit`
ne réserve pas seul la place sur le nœud ; d'autres usages peuvent remplir le
disque. [Documentation Kubernetes](https://kubernetes.io/docs/concepts/storage/ephemeral-storage/).

Le nouveau Secret `rappro-app-$environment`, clé `DJANGO_SECRET_KEY`, doit
contenir la clé applicative de cet environnement. **Réutiliser la clé existante**
si elle est déjà correctement gérée ; adapter la référence au Secret existant
si nécessaire. Ne pas prendre la clé locale par défaut et ne pas changer cette
clé implicitement. Si une rotation s'impose, la valider séparément en tenant
compte de l'invalidation des sessions/sélections signées.

Pour un Secret absent, après validation et depuis un fichier privé fourni par
le gestionnaire de secrets, sans secret dans l'historique de commandes :

```powershell
kubectl -n $namespace create secret generic "rappro-app-$environment" --from-file=DJANGO_SECRET_KEY=<CHEMIN_DU_FICHIER_PRIVE_EXISTANT>
```

Sauvegarder la base via la procédure d'exploitation existante. Avec une connexion
PostgreSQL d'exploitation déjà configurée par les variables sécurisées `PG*` :

```powershell
pg_dump --format=custom --file="$plan/before-export.dump"
$previous = kubectl -n $namespace get deployment $deployment -o json | ConvertFrom-Json
foreach ($field in @('uid','resourceVersion','generation','creationTimestamp','managedFields')) {
    $previous.metadata.PSObject.Properties.Remove($field)
}
$previous.PSObject.Properties.Remove('status')
$previous | ConvertTo-Json -Depth 100 | Set-Content -Encoding UTF8 "$plan/deployment.previous.json"
```

Conserver aussi l'image et les paramètres précédents dans le dossier privé de
déploiement. Ne pas committer le dump ni les fichiers contenant des secrets.

## 3. Arrêter, migrer et démarrer — après validation

Attendre la fin des imports et des exports ; demander une annulation depuis
l'interface si nécessaire, et attendre son état terminal. Attendre la fin des
téléchargements disponibles ou leur expiration avant tout changement de racine
de stockage. La stratégie existante `Recreate` implique une courte indisponibilité.

```powershell
kubectl -n $namespace scale deployment $deployment --replicas=0
kubectl -n $namespace wait --for=delete pod -l "app=$deployment" --timeout=180s
kubectl -n $namespace apply -f "$plan/exports-config.yaml"
kubectl -n $namespace apply -f "$plan/exports-pvc.yaml"
kubectl -n $namespace create -f "$plan/migrate.yaml"
$migrationJob = "rappro-exports-migrate-$environment-$($releaseSha.Substring(0,10))"
kubectl -n $namespace wait --for=condition=complete "job/$migrationJob" --timeout=600s
kubectl -n $namespace logs "job/$migrationJob"
```

Ne pas continuer si la migration échoue. Le Job exécute `migrate --noinput`
avec la même image et les secrets PostgreSQL existants ; les migrations 0041
et 0042 sont appliquées si elles manquent. Il ne réinitialise pas la base.
Une relance du même nom de Job exige un nouveau nom validé, pas un écrasement
aveugle de son statut.

```powershell
kubectl -n $namespace apply -f "$plan/deployment.yaml"
kubectl -n $namespace apply -f "$plan/service.yaml"
kubectl -n $namespace apply -f "$plan/ingress.yaml"
kubectl -n $namespace rollout status "deployment/$deployment" --timeout=600s
kubectl -n $namespace wait --for=jsonpath='{.status.phase}'=Bound "pvc/rappro-exports-$environment" --timeout=180s
kubectl -n $namespace get pods -l "app=$deployment" -o wide
```

Une StorageClass `WaitForFirstConsumer` peut laisser le PVC Pending jusqu'au
démarrage du pod : ne pas attendre son binding avant de créer ce consommateur.
Les quatre conteneurs partagent le même pod, ce qui évite les montages RWO
entre nœuds. Garder une seule réplique et `Recreate` avec ces volumes ; pour
plusieurs pods, revoir le stockage (RWX ou S3), sans improviser un montage RWO.
[Modes d'accès Kubernetes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#access-modes).

## 4. Contrôles légers et recette utile

```powershell
kubectl -n $namespace logs "deployment/$deployment" -c export-worker --tail=40
kubectl -n $namespace logs "deployment/$deployment" -c export-purger --tail=40
kubectl -n $namespace exec "deployment/$deployment" -c $deployment -- /app/.venv/bin/python /app/app-suivi-reconciliation/manage.py export_preflight
kubectl -n $namespace exec "deployment/$deployment" -c export-purger -- /app/.venv/bin/python /app/app-suivi-reconciliation/manage.py purge_exports
kubectl -n $namespace top pod --containers -l "app=$deployment"
```

Vérifier 4/4 conteneurs disponibles, les migrations et le stockage. L'import
garde son processus, ses ressources, son PVC et sa clé de verrou séparés.
Le worker et le purger sont automatiquement redémarrés par Kubernetes ; aucune
commande manuelle de lancement du worker n'est requise.

Faire d'abord un petit export avec un superadministrateur, vérifier le refus
d'un compte non autorisé, le suivi, l'annulation, la reconnexion, le téléchargement
et la purge. Après autorisation de la recette distante, faire **un export d'au
moins 300 000 lignes**, sans multiplier les paliers 10k/100k/300k. Conserver
durée, lignes finales, taille du XLSX, CPU/RAM, pic temporaire et temps de transfert.
Observer `top` et, au besoin, `du -sk /var/lib/rappro/export-tmp` dans le worker.
Une nouvelle campagne publiée pendant la fabrication peut faire refuser le
résultat au contrôle final : conserver ce comportement de cohérence.

Les timeouts ingress restent à 600 s **entre lectures**, la fabrication ne
bloquant plus la requête web. Le buffering de réponse est explicitement désactivé.
Faire confirmer les timeouts client/proxy amont et le contrôleur réellement
déployé. Le plafond de corps entrant ne limite pas la taille des réponses XLSX.

## 5. Retour arrière

Après arrêt des nouvelles générations et fin/annulation des exports actifs :

```powershell
kubectl -n $namespace scale deployment $deployment --replicas=0
kubectl -n $namespace wait --for=delete pod -l "app=$deployment" --timeout=180s
kubectl -n $namespace apply -f "$plan/deployment.previous.json"
kubectl -n $namespace rollout status "deployment/$deployment" --timeout=600s
```

Restaurer aussi les anciennes variables/ConfigMaps si elles ont changé. Le
code de repli doit être compatible avec le schéma 0042 et l'état Annulé (lot
B bis au minimum). Ne pas revenir aveuglément à un worker antérieur à l'annulation.
Ne pas exécuter de migration inverse 0041/0042, restaurer de dump ou supprimer
les PVC : le retour applicatif conserve la base et les fichiers temporaires
encore nécessaires. Une restauration de base relève d'une procédure distincte.
