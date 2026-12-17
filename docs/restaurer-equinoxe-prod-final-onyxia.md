# Restaurer la base finale Equinoxe sur Onyxia

Procédure d’exploitation uniquement ; aucune commande distante n’a été exécutée pendant la préparation locale.

1. Utiliser PostgreSQL **18** et les outils clients `pg_restore`/`psql` **18**, comme la base cible fournie et la restauration locale vérifiée. Le dump contient toute la base applicative, utilisateurs et portefeuilles compris ; aucune exécution de `migrate_validations` n’est nécessaire après restauration.
2. Copier le dump et son fichier SHA-256 dans un espace privé du conteneur d’exploitation. Ne pas les placer dans Git ou un espace public.
3. Configurer un service libpq `equinoxe_cible` vers la **base vide** prévue sur Onyxia, avec un rôle propriétaire applicatif autorisé à créer les objets. Fournir l’authentification par un secret monté (`PGPASSFILE`) ou le dispositif sécurisé de l’environnement ; aucun mot de passe dans les arguments ou l’historique shell.
4. Maintenir les processus applicatifs et workers arrêtés pendant la restauration. Le mode maintenance applicatif est déjà ACTIVE dans le dump.

```bash
# Les chemins de connexion et secrets sont fournis par les montages privés de l’environnement.
export PGSERVICEFILE=/chemin/prive/pg_service.conf
export PGPASSFILE=/chemin/prive/pgpass

sha256sum --check equinoxe_prod_final.dump.sha256
pg_restore --version
psql 'service=equinoxe_cible' -X -v ON_ERROR_STOP=1 -c 'SHOW server_version;'

# Refuser une base cible déjà utilisée : pas de --clean ni d’écrasement implicite.
psql 'service=equinoxe_cible' -X -v ON_ERROR_STOP=1 \
  -c "SELECT count(*) AS tables_publiques FROM pg_tables WHERE schemaname='public';"
# Le résultat attendu avant restauration est 0.

pg_restore --no-owner --no-privileges --exit-on-error --single-transaction \
  --dbname='service=equinoxe_cible' equinoxe_prod_final.dump

# Constater les résultats avant de démarrer les consommateurs.
psql 'service=equinoxe_cible' -X -v ON_ERROR_STOP=1 \
  -c 'SELECT state FROM maintenance_maintenancestate WHERE id=1;'
# Résultat attendu : ACTIVE.
```

Depuis le répertoire `app-suivi-reconciliation` de la version applicative livrée, avec sa configuration Django pointant sur la base restaurée :

```bash
python manage.py check
python manage.py migrate --check
```

Comparer les compteurs métier au rapport de préparation livré avec le dump. Le rôle propriétaire local n’est pas requis : les propriétaires et ACL ne sont pas transportés, et la restauration locale a été réalisée sous un autre propriétaire, dans une instance où le rôle d’origine n’existe pas.

Après configuration des services et vérification de l’accès de l’administrateur légitime, démarrer l’application en conservant la maintenance ACTIVE. La levée de maintenance reste une décision d’exploitation, depuis le panneau administrateur ou la commande existante :

```bash
python manage.py maintenance_normal --reason 'Contrôles de restauration terminés et ouverture autorisée'
```

Ne pas lancer cette dernière commande avant l’autorisation d’ouverture. Les rejets de portefeuille et restrictions d’export déjà identifiés sont détaillés dans le rapport privé ; la restauration ne les corrige pas et n’attribue aucun droit supplémentaire.
