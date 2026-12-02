# Mise en production de l'application de reconciliation

## Etape 1 : Vréifier les chemins relatifs de l'pplication

## Etape 2 : Préparer Django pour une mise en production
+   Configuration
    -   DEBUG = False
    -   ALLOWED_HOSTS = []
    -   SECRET_KEY = os.environ["]
+   Installation de l'application via un service vscode sur le sspcloud
    -   Problème sur les fichier statics : onyxia les servt via un sous chemin
        ==> Correction :
        ```
        STATIC_URL = "/proxy/8000/static/"
        ```

        ```
        from django.conf import settings
        from django.contrib.staticfiles.views import serve
        from django.urls import re_path

        if settings.DEBUG:
            urlpatterns += [
                re_path(r"^static/(?P<path>.*)$", serve),
            ]
        ```
    -   Problème de ALLOWED_HOST et connexion à l'application lié au CSRF:

        ```
        CSRF_TRUSTED_ORIGINS = [
            "https://user-hdkaramoko-807581-0.user.lab.sspcloud.fr",
        ]
        ```
    -   Création d'un superuser
    -   Problème de navigation
        *   La home page fonctionne, les autres retirent pas le proxy/8000
        *   On ne peut pas résoudre ce problème car une solution propre nécessite d'avoir le FORCE_SCRIPT. le faisant, on empêche le login et le logout
        *   La solution c'est de ne pas se limiter à ces détails qui sont éphémères dans notre mise en prod. C'est spécifique à Onyxia, et le déploiement résoudra cela.


+   Installation de Gunicorn
    -   Gunicorn est un serveur applicatif qui permet de faire tourner WSGI
    -   L'utilisateur se connecte à son navigateur (client) et envoie uen requête qui passe par un reverse proxy
    -   Gunicorn est celui qui reçoit les requêtes et les transmets à django et fait le sens inverse aussi
    -   Il gère plusieurs processus /workers pour servir l'appli proprement.
    -   WSGI c'est ce qui fait l'interface (traducteur) entre Gunicorn et Django
    -   Installation :
        ```
        uv add gunicorn
        ```
    -   Lancement de gunicorn
        *   bind signiefie faut écouter sur le port 8000
        ```
        uv run gunicorn --chdir app-suivi-reconciliation config.wsgi:application --bind 0.0.0.0:8000
        ```

+   Installation de WhiteNoise
    -   Gunicorn est le serveur applicatif et il ne gère pas les fichiers statics (css, js)
    -   L'objectif de WhiteNoise est donc de servir proprement ces fichiers
    -   Dans django, il y a deux notions :
        *   STATIC_ROOT : Qui rassemble tous les fichiers Django pour la production
        *   STATICFILES_DIR : Qui est le répertoire sur disque des fichiers statics
        *   A ce stade on a :
            ```
            STATICFILES_DIRS = [BASE_DIR / "static"]
            STATIC_ROOT = BASE_DIR / "staticfiles"
            ```
    -   Nous allons regrouper tous ces fichiers statics dans un répertoire dédié :
        *   WhiteNoise interviendra à ce stade et permettra à Django de servir lui même les fichiers statics
        *   L'alternative aurait été d'installer nginx pour le faire
        *   Installation :
            ```
            uv add whitenoise
            ```
        *   Il faut ensuite s'assurer que WhiteNoise est autorisé parmi les middlewares de Django
        *   On va déclarer WhiteNoise comme point d'entrée pour nos statics
            ```
            STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
            ```
        *   Commande :
            ```
            uv run python app-suivi-reconciliation/manage.py collectstatic
            ```
        *   Cette commande va créer un répertoire staticfiles qui va regrouper tous les fichiers statics et y ajouter d'autres éléments


+   [Alternative-1] Dockerisation de l'application
    -   Le but de la Dockerisation est de constituer uen image autonome de l'application qui va contenir :
        *   Mon code
        *   Python
        *   Les dépendances
        *   Gunicorn
        *   Les fichiers statics collectés
    -   Docker c'est un système à part qui se charge du build de l'application. Il ne s'installe pas dans le venv
    -   On commence par créer un dockerfile à la racine du repo :
        *   C'est un fichier sans extension
        *   Avec une structure stable : Base --> Dossier de travail --> Dépendances --> Code --> Préparation --> Port --> Commande de démarrage
    -   On crée ensuite un .dockerignore pour les fichiers qui doivent être ignorés
    -   Dans le terminal, on va ensuite lancer le build de l'application avec la commande
        ```
        docker build -t rapproche-sage-atlas:0.1
        ```
    -   Dans la mesure ou docker n'est pas disponible sur onyxia, on va faire le build avec github dans une logique de CI


+   [Alternative-2] On automatise la construction de l'image docker
    -   En fait, github dans sa chanie de CI met à disposition une machine virtuelle et temporaire sur laquelle docker est installée
    -   C'est l'intégration continue
    -   On fait en sorte que à chaque push sur la branche main -> Github Actions démarre une VM Ubuntu -> Docker construit l'image -> L'image est poussée dans GHCR
    -   Du coup, cela n'exonère pas de créer le dockerfile. Il faut le faire anyway
    -   Les étapes :
        *   Créer le dockerfile et le .dockerignore
        *   Créer un dossier .github/workflows/docker.yml
        *   Déclencher le workflow en envoyant un commit du code : git add -> git commit -> git push
        *   On peut alors aller sur github, dans package et voir l'url du package qui a été créé : ghcr.io/hdkaramoko/rappro-sage-atlas:0.1 (référence de l'image)

+   Déploiement depuis kubernetes sur onyxia
    -   On s'addure que le service vscode quo'n a démarré c'est bien en mode admin
    -   On crée un répertoire k8s et un fichier deployment.yaml à l'intérieur
    -   Le package étant privé, il faut une connexion entre kubernetes et le registry
    -   Créer dans github un Personal Access Token GitHub (PATG) : onyxia-ghcr-rappro-sage-atlas
        -> Settings --> developer settings --> personnal access token --> Token classic -> Générer new token classic -> Note = nom -> Read package -> Validité
    -   Créer un secret pour permettre la connexion entre kubernetes et le docker registry
        ```
        kubectl create secret docker-registry ghcr-secret \
        --docker-server=ghcr.io \
        --docker-username=TON_USER_GITHUB \
        --docker-password=TON_TOKEN_GITHUB \
        --namespace=NAMESPACE
        ```
    -   Faire la commande : kubectl apply -f k8s/deployment.yaml qui va exécuter les instruction yaml qu'on lui a fourni précédemment
    -   On peut sa'ssurer que l'application est en train de tourner si on a le statut running avec la commande : kubectl get pods
    -   On peut voir le log d'excution avec : kubectl logs -l app=rappro-sage-atlas

+   Création d'un service kubernetes pour exposer le port 8000
    -   Dans k8s, créer un fichier service.yaml
    -   Contenu a voir, mais cela précise le targetPort qui est celui écouté par gunicorn : 8000. Le service lui, écoute via le port 80
    -   On applque alors les instructions du yaml avec : kubectl apply -f k8s/service.yaml
    -   Cela crée le service
    -   On peut vérifier avec : kubectl get service rappro-sage-atlas
    -   A ce stade, ce service est accessible à l'intérieur du de kubernetes, mais pas sur internet
    -   L'étape de l'ingress permettra de mettre tout ceci à disposition

+   Créer l'ingress pour exposer l'application sur internet
    -   Création dans le dossier k8s de ingress.yaml
    -   L'ingress définit du coup le nom d'hôte : rappro-sage-atlas.lab.sspcloud.fr qui utilise le service : rappro-sage-atlas qui écoute via le port : 80
    -   On applque alors les instructions du yaml avec : kubectl apply -f k8s/ingress.yaml
    -   On peut vérifier avec : kubectl get ingress rappro-sage-atlas

+   Finalité
    -   Vérifier que le nom d'hôte est dans les django allowed host et dans les CSRF_Trusted_Origin
    -   Après chaque modification, il es nécessaire de redémarrer le pod pour qu'il prenne en compte la nouvelle image
    -   Générer une django secret key : python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
    -   Attention, la clé doit rester stable. Elle permet à Django de signer certaines actions
    -   Création d'un super user
        *   Appliquer les migrations à la BDD : kubectl exec -it deployments/rappro-sage-atlas -- sh -c 'cd /app/app-suivi-reconciliation && uv run python manage.py migrate'
        *   kubectl exec -it deployment/rappro-sage-atlas -- sh -c 'cd /app/app-suivi-reconciliation && uv run python manage.py createsuperuser'

+   Automatisation du déploiement (Pas faisable sur mon cluster qui est privé)
    -   Jusqu'ici, quand on a une nouvelle image de l'application crée depuis github actions, il fallait redéployer l'application via kubernetes :
        ```
        kubectl apply -f k8s/deployment.yaml --> pour réappliquer le déploiement
        kubectl rollout restart deployment rappro-sage-atlas --> pour forcer le déploiement si on rejoue sur un même tag
        ```
    -   Ce déploiement est donc manuel
    -   L'objectif de cette section est d'automatiser ce déploiement à travers notamment la CD (Continue Delivery)
    -   Cela consistera à donner à GITHUB la possibilité de faire kubectl apply -f sur notrecluster kubernetes
    -   Etape 1 : Créer un fichier ```github-actions-serviceaccount.yaml``` dans le dossier k8s
        *   Les commandes suivantes permettent de vérifier qu'on peut bien créer un serviceAccounts dans son namespace kubernetes
            ```
            kubectl auth can-i create serviceaccounts
            kubectl auth can-i create roles
            kubectl auth can-i create rolebindings
            ```
        *   Créer le fichier de contrat yaml
        *   Populate
        *   Appliquer ce contrat avec : ```kubectl apply -f k8s/github-actions-serviceaccount.yaml```

    -   Etape 2 : Donner au ServiceAccount les droits nécessaires (le minimum de droits)
        *   Créer un fichier ```github-actions-role.yaml``` dans k8s
        *   Populate ce fichier
        *   Créer le fichier ```github-actions-rolebinding.yaml``` dans k8s
        *   Populate
        *   Ce qui se passe c'est qu'pn crée un yaml qui définit un certain rôle (des permissions)
        *   Ensuite, on attribue ce role à un agent déployer : github-actions-deployer
        *   On applique alors le contrat de ces deux fichiers yaml:
            ```
            kubectl apply -f k8s/github-actions-role.yaml
            kubectl apply -f k8s/github-actions-rolebinding.yaml
            ```
    -   Etape 3 : Création d'un token dédié au ServiceAccount
        *   L'idée est de généer un token qui sera de kubernetes qui sera chargé dans github et permettra les va-et-viens
        *   La commande ```kubectl create token github-actions-deployer```
        *   Ce stoken sera repris par github pour authentifier ses requêtes au cluster
    
    -   Etape 4 : Faire le lien entre les services
        *   Pour établir la connexion, il faudra 3 choses : 
            1.  KUBE_SERVER = Adresse de l'API Kubernetes
            2.  KUBE_TOKEN = Identité du ServiceAccount
            3.  KUBE_CA_CERT = Certificat pour vérifier le serveur qui demande
        *   La commande ```kubectl cluster-info``` permetd'avoir l'adresse de l'API

+   Mise en place d'une branche de dev pour la preprod
    -   Création de dossiers dans k8s : dev et prod
    -   Tous les fichier des déploiement à ce stade sont basculés dans la prod
    -   On recrée les même dans le dpssier dev en rajoutant dev à la fin des name, info, etc.
    -   Il faut surtout s'assurer qu'on est sur la branche dev. Cette branche sera appliquée sur la main ultérieuement
    -   Construction des 3 manifests et application avec les commandes : 
        ```
        kubectl apply -f k8s/dev/deployment.yaml
        kubectl apply -f k8s/dev/service.yaml
        kubectl apply -f k8s/dev/ingress.yaml
        ```
    -   Coté django : rajouté la nouvelle URL aux trusted CSRF et ALLOWED_HOST
    -   A ce stade, la commande ```kubectl get pods``` donne invalidImageName car le tag indiqué dans le manifest ne correspond à rien
    -   Notons que les parties où nous avons indiquées SHA dans les manifests doivent êtremodifiées à chaque push et création image
    -   Une autre façon est de laisser cette info générique dans les manifest et d'appliquer la commande en modifiant directement :
        ```
        kubectl set image deployment/rappro-sage-atlas-dev rappro-sage-atlas-dev=ghcr.io/hdkaramoko/rappro-sage-atlas:dev-30630d3...
        ```
    -   Mais du coup le sha, on le récupère avec la commande : ```git rev-parse HEAD```
    -   Migration et création du superuser
        *   Appliquer les migrations à la BDD : ```kubectl exec -it deployments/rappro-sage-atlas-dev -- sh -c 'cd /app/app-suivi-reconciliation && uv run python manage.py migrate'```
        *   ```kubectl exec -it deployment/rappro-sage-atlas-dev -- sh -c 'cd /app/app-suivi-reconciliation && uv run python manage.py createsuperuser'```

## Etape 3 : Migration de la base de données SQLite vers PostgreSQL
+   Sauvegarde de la base existante :
    -   Lancer la commande : ```cp app-suivi-reconciliation/db.sqlite3 app-suivi-reconciliation/db.sqlite3.backup```
    -   Vérifier l'intégrité de la BDD : (On exécute un code python dans le terminal sans créer de fichier .py)
        ```
            python - <<'PY'
            import sqlite3

            db = sqlite3.connect("db.sqlite3")
            print(db.execute("PRAGMA integrity_check").fetchone())
            db.close()
            PY
        ```
    -   Le résultat attendu est ok (intégrité structurelle - tables, indexes, etc - référentielles - relations entre les données respectées, données - unicité, obligatoire, etc)
    -   Explication de la syntaxe :
        *   python - : permet de demander à python de lire le code qui va suivre
        *   << : c'est un opérateur du shell appelé "Here document" et qui permet de fournir plusieurs lignes de texte à une commande
        *   'PY' : délimiteur qui indique où commence et où se termine le code. Les guillemets pour empêcher le shell d'interpréter son contenu

+   Création du service PostgreSQL pour l'nevironnement de dev
    -   Copie des credentials dans les variables d'environnements du projet

+   Import du module python de connexion à postgres : ```uv add "psycopg[binary]"```

+   Adapter le fichier settings.py
    -   Articulation entre variables d'environnement et settings.py

+   Le cablage est fait à cette étape, on procède à l'évaluation de celui-ci et l'identification des migrations :
    ```
        uv run python app-suivi-reconciliation/manage.py check
        uv run python app-suivi-reconciliation/manage.py showmigrations
        uv run python app-suivi-reconciliation/manage.py migrate
    ```

+   Visualisation de la base de données depuis l'interface pgadmin
    -   Création du service pgadmin
    -   Connexion au service avec les credentials
    -   Accès bdd : autodiscovery > postgresql-cnpg-* > Bases de données > DB_NAME > Schémas > public > Tables 

+   Export des données sqlite
    -   Django prévoit une fonction d'export des données d'une BDD. Pour cela, il faut recabler sqlite et faire la syntaxe suivante 
    -   Syntaxe : 
        ```
        uv run python app-suivi-reconciliation/manage.py dumpdata \
        --natural-foreign \
        --natural-primary \
        --all \
        --exclude=contenttypes \
        --exclude=auth.Permission \
        --exclude=sessions \
        --output=app-suivi-reconciliation/data_export.json.gz
        ```
    -   Il peut arriver que cette commande ne fonctionne pas. Dans ce cas, premier réflexe, c'est de regarder les migrations. Certaines non appliquées
    -   Cabler à nouveau la BDD sur l'instance postgres
    -   Exécuter la commande suivante qui va charger les données exportées vers la nouvelle base:
        ```
        uv run python app-suivi-reconciliation/manage.py loaddata app-suivi-reconciliation/data_export.json.gz
        ```
    -   Ainsi, toutes les données de la base sqlite sont transférées vers la nouvelle base
+   Réinitialiser les séquences
    -   PostgreSQL utilise des séquences pour certaines clés primaires auto-incrémentées.
    -   L'objectif est donc de réinitialiser ces séquences pour éviter des collisions
    -   On le fait pour toutes les applications déclarées dans le projet django
    -   La syntaxe :
        ```
        uv run python app-suivi-reconciliation/manage.py sqlsequencereset accounts
        uv run python app-suivi-reconciliation/manage.py sqlsequencereset projects
        uv run python app-suivi-reconciliation/manage.py sqlsequencereset reconciliation
        uv run python app-suivi-reconciliation/manage.py sqlsequencereset imports_app
        uv run python app-suivi-reconciliation/manage.py sqlsequencereset dashboard
        ```
+   Modification du manifest de déploiement
    -   Rajout des éléments de connexion de la DB au manifest
    -   Initialiser postgresql avec la syntaxe de migration : ```uv run python app-suivi-reconciliation/manage.py migrate```
    -   Appliquer le nouveau déploiement du pod - attention, il faut récupérer le sha de l'ancien
        ```
        kubectl apply -f k8s/dev/deployment.yaml
        kubectl set image deployment/rappro-sage-atlas-dev rappro-sage-atlas-dev=ghcr.io/hdkaramoko/rappro-sage-atlas:dev-<SHA>
        kubectl rollout status deployment/rappro-sage-atlas-dev -n user-hdkaramoko --timeout=120s
        ```
    -   Faire les migrations

    -   Pour la prod
        ```
        kubectl apply -f k8s/prod/deployment.yaml
        kubectl set image deployment/rappro-sage-atlas rappro-sage-atlas=ghcr.io/hdkaramoko/rappro-sage-atlas:prod-<SHA>
        kubectl rollout status deployment/rappro-sage-atlas -n user-hdkaramoko --timeout=120s
        ```

Accorder les privileges pour des requetes
+   Identifier le pod PostgreSQL : ```kubectl get pods -n user-hdkaramoko | grep postgresql-cnpg-555845```
+   Ouvrir une session PostgreSQL : ```kubectl exec -it -n user-hdkaramoko <nom-du-pod> -- psql -U postgres -d defaultdb```
+   Accorder les droits à ton utilisateur : 
    ```
        GRANT USAGE ON SCHEMA public TO "user-hdkaramoko";
        GRANT SELECT, INSERT, UPDATE, DELETE  ON ALL TABLES IN SCHEMA public TO "user-hdkaramoko";
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.accounts_user_groups_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.accounts_user_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.accounts_user_user_permissions_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.auth_group_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.auth_group_permissions_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.auth_permission_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.django_admin_log_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.django_content_type_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.django_migrations_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.imports_app_importbatch_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.imports_app_transactionobservation_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.projects_portfolioimport_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.projects_project_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.projects_projectportfolio_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_campaign_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_campaignglobalcontrol_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_campaigngroup_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_campaigninventory_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_campaignreview_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_campaignsageentry_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_controlcontribution_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_correctionhistory_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_importrevision_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_linereview_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_multiplecontrol_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_multipleevent_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_reconciliationtransaction_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_reviewevent_id_seq TO "user-hdkaramoko";
        GRANT ALL ON SEQUENCE public.reconciliation_reviewgroup_id_seq TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.accounts_user TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.accounts_user_groups TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.accounts_user_user_permissions TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.auth_group TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.auth_group_permissions TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.auth_permission TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.django_admin_log TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.django_content_type TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.django_migrations TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.django_session TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.imports_app_importbatch TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.imports_app_matchingjob TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.imports_app_transactionobservation TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.projects_portfolioimport TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.projects_project TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.projects_projectportfolio TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_campaign TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_campaignglobalcontrol TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_campaigngroup TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_campaigninventory TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_campaignreview TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_campaignsageentry TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_controlcontribution TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_correctionhistory TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_importrevision TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_linereview TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_multiplecontrol TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_multipleevent TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_reconciliationtransaction TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_reviewevent TO "user-hdkaramoko";
        GRANT ALL ON TABLE public.reconciliation_reviewgroup TO "user-hdkaramoko";
    ```

## Etape 4 : Suppression de la BDD et renouvèlement (sur version de dev)
+   Etape 1 : Identification de la base de donnée concernée
    ```
    kubectl get pods -n user-hdkaramoko     # Pour identifier tous les pods du namespace
    kubectl get clusters.postgresql.cnpg.io -n user-hdkaramoko  # Pour identifier tous les pods utilisant le service postgres
    ```

+   Etape 2 : Attribution de variables pour la suite
    -   Identifier le user django : 
    ```
    kubectl exec -n "$NS" deployment/"$DEPLOY" -- uv run python app-suivi-reconciliation/manage.py shell -c "from django.db import connection; print(connection.settings_dict['USER'])"
    ```

    -   Identifier les éléments de connexion de l'application
        ```
        kubectl exec -n "$NS" deployment/"$DEPLOY" -- uv run python app-suivi-reconciliation/manage.py shell -c "from django.db import connection; print(connection.settings_dict)"
        ```

    -   Création des variables
    ```
    export NS=user-hdkaramoko
    export DEPLOY=rappro-sage-atlas-dev
    export PG_POD=postgresql-cnpg-555845-1
    export DB_NAME=app
    export DB_USER=app
    ```

+   Etape 3 : Sauvegarde de la base dans un répertoire
    -   Création du répertoire : ```mkdir -p ~/work/backups```
    -   Lancer de la sauvegarde : 
        ```
        kubectl exec -n "$NS" "$PG_POD" -c postgres -- pg_dump -U postgres -d "$DB_NAME" -Fc > ~/work/backups/rappro_sage_atlas_avant_reset.dump
        ```
    -   Vérifier le contenu de la sauvegarde :
        ```
        pg_restore -l ~/work/backups/rappro_sage_atlas_avant_reset.dump
        ```

+   Etape 4 : Arrêter django
    -   On empêche l'applictation de continuer à écrire dans postgres, notamment en retirant le replica
    -   Syntaxe : ```kubectl scale deployment "$DEPLOY" --replicas=0 -n "$NS"```
    -   On vérifie que le pods n'existe plus : ```kubectl get pods -n "$NS"```

+   Etape 5 : Entrer dans PostgreSQL
    -   Syntaxe d'ouverture de la base : 
        ```
        kubectl exec -it -n "$NS" "$PG_POD" -c postgres -- psql -U postgres -d "$DB_NAME"
        ```
    -   Vérifier la base en cours et l'utilisateur
        ```
        SELECT current_database(), current_user;
        ```
    -   Vérifier que la base n'est pas en mode maintenance : réponse attendue f
        ```
        SELECT pg_is_in_recovery();
        ```
    -   Vérifier le propriétaire du schéma
        ```
        SELECT nspname, pg_get_userbyid(nspowner) AS owner FROM pg_namespace WHERE nspname = 'public';
        ```

+   Etape 6 : Supprmimer les tables et recréer le schéma
    -   Suppression du schéma
        ```
        DROP SCHEMA public CASCADE;
        ```
    -   Création du nouveau schéma
        ```
        CREATE SCHEMA public;
        ```
    -   Attribution du schéma à l'utilisateur de l'application (permet d'éviter les erreurs de permission)
        ```
        ALTER SCHEMA public OWNER TO app;
        GRANT USAGE, CREATE ON SCHEMA public TO app;
        ```
    -   Permettre que l'utilisateur depuis kubernetes aiet accès à la base
        ```
        GRANT USAGE, CREATE ON SCHEMA public TO "user-hdkaramoko";
        ```
    -   Vérifier que c'est au bon utilisateur django
        ```
        SELECT nspname, pg_get_userbyid(nspowner) AS owner FROM pg_namespace WHERE nspname = 'public';
        ```
    -   Fermer postgres
        ```
        \q
        ```
    -   Dans pgAdmin
        ```
        clic droit sur le server postgresql-cnpg-555845 > propriétés > bdd de maintenace = app > vérifier username et mdp
        ```

+   Etape 7: Relancer django et appliquer les migrations
    -   Syntaxe pour relancer le replica : 
        ```
        kubectl scale deployment "$DEPLOY" --replicas=1 -n "$NS"
        ```
    -   L'accès à l'application devriait être interdit à ce stade aux users
    -   Vérifier que le prod est déployé
        ```
        kubectl get pods -n "$NS"
        ```
    -   Lancer les migrations :
        ```
        kubectl exec -n "$NS" deployment/"$DEPLOY" -- uv run python app-suivi-reconciliation/manage.py migrate --noinput
        ```
    -   Vérifier l'état des migrations
        ```
        kubectl exec -n "$NS" deployment/"$DEPLOY" -- uv run python app-suivi-reconciliation/manage.py showmigrations
        ```
   -   Le mode maintenance étant activé, il faut le désactiver
        1. Regarder l'aide sur la fonction de maintenance :
            ```
            kubectl exec -n user-hdkaramoko   deployment/rappro-sage-atlas-dev -- uv run python app-suivi-reconciliation/manage.py help | grep -i maintenance
            uv run python app-suivi-reconciliation/manage.py help maintenance_normal # Dans vscode
            ```
        2. Désactiver la maintenance
            ```
            kubectl exec -it -n user-hdkaramoko deployment/rappro-sage-atlas-dev -- uv run python app-suivi-reconciliation/manage.py maintenance_normal --reason "Fin de migration PostgreSQL - réouverture de l'application"
            ```
    -   Recréer le superuser
        ```
        kubectl exec -it -n "$NS" deployment/"$DEPLOY" -- uv run python app-suivi-reconciliation/manage.py createsuperuser
        ```
    -   Vérifier la structure PostgreSQL : 
        ```
        kubectl exec -it -n "$NS" "$PG_POD" -c postgres -- psql -U postgres -d "$DB_NAME"
        \dt public.*
        ```

## Etape 5 : Suppression des données de l'application et rechargement
+   Identification du pods PostgreSQL
    -   Identification : ```kubectl get clusters.postgresql.cnpg.io -n user-hdkaramoko```
    -   Création des variables pour la suite :
        ```
        export NS=user-hdkaramoko
        export DEPLOY=rappro-sage-atlas-dev
        export PG_POD=postgresql-cnpg-555845-1
        export DB_NAME=app
        export DB_USER=app
        ```
+   Sauvegarde de la base
    -   Création du dossier pour keep les sauvegarde : ```mkdir -p ~/work/backups```
    -   Création du fichier de sauvegarde : ```kubectl exec -n "$NS" "$PG_POD" -c postgres -- pg_dump -U postgres -d "$DB_NAME" -Fc > ~/work/backups/rappro_sage_atlas_dev_ddmmaaaa.dump```
    -   Vérifier le contenu : ```pg_restore -l ~/work/backups/rappro_sage_atlas_dev_ddmmaaaa.dump```

+   Mise à l'arrêt de l'application
    -   Commande d'arrêt (suppression du replica) : ```kubectl scale deployment "$DEPLOY" --replicas=0 -n "$NS"```

+   Connexion à Postgres avec un utilisateur avec les bons droits
    -   Commande d'entrée dans postgres : ```kubectl exec -it -n "$NS" "$PG_POD" -c postgres -- psql -U postgres -d "$DB_NAME"```
    -   Vérifier qu'on a la bonne base : ```SELECT current_database(), current_user;```
    -   Vérifier le proprio du schéma (app): 
        ```
        SELECT
            nspname,
            pg_get_userbyid(nspowner) AS owner
        FROM pg_namespace
        WHERE nspname = 'public';            
        ```

+   Supprimer les tables et recréer le schéma
    -   Supprimer le schéma : ```DROP SCHEMA public CASCADE;```
    -   Recréer le schéma : ```CREATE SCHEMA public;```
    -   Attribuer ce schéma à l'utilisateur DJANGO : ```ALTER SCHEMA public OWNER TO nom_utilisateur_django;```
    -   Quitter : ```\q```

+   Relancer django et appliquer les migrations
    -   Relancer le replica : ```kubectl scale deployment "$DEPLOY" --replicas=1 -n "$NS"```
    -   Relancer lesz migrations : ```kubectl exec -n "$NS" deployment/"$DEPLOY" -- uv run python app-suivi-reconciliation/manage.py migrate --noinput```

+   Recréer le superuser
    -   Superuser : ```kubectl exec -it -n "$NS" deployment/"$DEPLOY" -- uv run python app-suivi-reconciliation/manage.py createsuperuser```

+   Vérifier la structure de postgres
    -   Rentrer dans postgres : ```kubectl exec -it -n "$NS" "$PG_POD" -c postgres -- psql -U postgres -d "$DB_NAME"```
    -   Liste des tables : ```\dt public.*```


## Récapitulatif syntaxes
+   Déploiement kubernetes
    ```
    SHA=$(git rev-parse HEAD)
    IMAGE="ghcr.io/hdkaramoko/rappro-sage-atlas:dev-${SHA}"
    kubectl set image deployment/rappro-sage-atlas-dev rappro-sage-atlas-dev="$IMAGE" matching-worker="$IMAGE" prepare-import-directory="$IMAGE"

    ```

+   Vérifier le déploiement
    ```
    kubectl rollout status deployment/rappro-sage-atlas-dev
    ```

+   Afficher les logs
    ```
    kubectl -n "$NS" logs deployment/"$DEPLOY" -c "$DEPLOY" -f --tail=100
    kubectl -n "$NS" logs deployment/"$DEPLOY" -c matching-worker -f --tail=100
    ```

+   Déployer les évolutions sur une nouvelle branche (PROD, PREPROD)
    ### 1. Correspondance des environnements

    | Paramètre | PREPROD | PROD |
    |---|---|---|
    | Branche Git (CI historique) | `preprod` | `main` |
    | Préfixe image GHCR | `preprod-` | `prod-` |
    | Répertoire manifests | `k8s/preprod` | `k8s/prod` |
    | Deployment / conteneur web | `rappro-sage-atlas-preprod` | `rappro-sage-atlas` |
    | Service PostgreSQL (configuration historique) | `postgresql-cnpg-911218-rw` | `postgresql-cnpg-140796-rw` |
    | Namespace | `user-hdkaramoko` | `user-hdkaramoko` |

    **Attention :** la branche de production est `main` dans le workflow Docker de l'archive antérieure, mais le tag de l'image commence par `prod-`. Vérifier le workflow actuel si cette convention a changé. Les nouveaux manifests PREPROD/PROD n'ont pas été fournis : les noms de Jobs ci-dessous sont des conventions proposées à contrôler dans les YAML réels. Ne pas copier les secrets ou le PVC de DEV vers un autre environnement.

    ### 2. Initialiser les variables

    Exécuter uniquement le bloc correspondant à l'environnement cible. Le SHA doit être celui du commit dont l'image a effectivement été publiée sur GHCR (vérifier GitHub Actions). Les manifests locaux doivent correspondre à cette version.

    #### DEV

    ```bash
    git switch dev
    git pull --ff-only

    SHA="SHA_COMPLET_DE_L_IMAGE_PREPROD"
    ENV=dev
    NS=user-hdkaramoko
    DEPLOY=rappro-sage-atlas-dev
    IMAGE="ghcr.io/hdkaramoko/rappro-sage-atlas:dev-${SHA}"
    MIGRATION_BASE=rappro-imports-migrate-dev
    MIGRATION_JOB="${MIGRATION_BASE}-${SHA:0:8}"
    ```

    #### PREPROD

    ```bash
    git switch preprod
    git pull --ff-only

    SHA="SHA_COMPLET_DE_L_IMAGE_PREPROD"
    ENV=preprod
    NS=user-hdkaramoko
    DEPLOY=rappro-sage-atlas-preprod
    IMAGE="ghcr.io/hdkaramoko/rappro-sage-atlas:preprod-${SHA}"
    MIGRATION_BASE=rappro-imports-migrate-preprod
    MIGRATION_JOB="${MIGRATION_BASE}-${SHA:0:8}"
    ```

    #### PROD

    Après validation de la PREPROD, sauvegarde PostgreSQL vérifiée et validation humaine de la mise en production :

    ```bash
    git switch main
    git pull --ff-only

    SHA="SHA_COMPLET_DE_L_IMAGE_PROD"
    ENV=prod
    NS=user-hdkaramoko
    DEPLOY=rappro-sage-atlas
    IMAGE="ghcr.io/hdkaramoko/rappro-sage-atlas:prod-${SHA}"
    MIGRATION_BASE=rappro-imports-migrate-prod
    MIGRATION_JOB="${MIGRATION_BASE}-${SHA:0:8}"
    ```

    Les commandes suivantes sont communes aux deux environnements. Réinitialiser les variables avant de changer de cible ou de terminal.

    ### 3. Contrôles préalables

    ```bash
    kubectl config current-context
    kubectl -n "$NS" get deployment "$DEPLOY"
    kubectl get storageclass
    kubectl -n "$NS" get resourcequota,pvc
    kubectl -n "$NS" get pods,svc
    kubectl -n "$NS" get endpointslices -o wide | grep postgres
    ls "k8s/$ENV/"{imports-pvc,imports-migrate,deployment}.yaml
    ```

    Vérifier la connexion de l'application existante à PostgreSQL :

    ```bash
    kubectl -n "$NS" exec deployment/"$DEPLOY" -c "$DEPLOY" -- \
    uv run python app-suivi-reconciliation/manage.py shell -c \
    "from django.db import connection; c=connection.cursor(); c.execute('SELECT current_database(), current_user, inet_server_addr()'); print(c.fetchone())"
    ```

    Vérifier que PostgreSQL est démarré dans Onyxia et que la base est celle de l'environnement cible. En cas de première installation sans Deployment existant, vérifier le service PostgreSQL séparément.

    Inspecter les manifests avant application : namespace, nom de Job, placeholders d'image, service et secrets PostgreSQL, nom du PVC propre à l'environnement, volume et noms des conteneurs (`matching-worker`, `prepare-import-directory`, web). Vérifier notamment que le mode d'accès et la stratégie de rollout sont compatibles avec le PVC. Ne pas poursuivre si un fichier manque ou cible DEV. Adapter `MIGRATION_BASE` au nom réel du Job dans le YAML si nécessaire.

    ### 4. Première installation uniquement — PVC

    ```bash
    kubectl -n "$NS" apply -f "k8s/$ENV/imports-pvc.yaml"
    kubectl -n "$NS" get pvc
    ```

    Le modèle DEV prévoit 20 Gi. Confirmer cette capacité et les quotas pour chaque environnement. Le PVC doit être `Bound` avant utilisation (avec une StorageClass `WaitForFirstConsumer`, il peut rester `Pending` jusqu'au premier pod consommateur). Ne jamais supprimer le PVC pour une mise à jour courante.

    ### 5. A — Migrations (première installation et versions avec migrations)

    Avant une migration, vérifier qu'aucun import n'est actif et que la migration est compatible avec la version web/worker encore déployée. Sinon prévoir une fenêtre de maintenance avec arrêt des traitements selon le mode opératoire applicatif. En PROD, vérifier la sauvegarde et le plan de restauration.

    ```bash
    sed \
    -e "s|${ENV}-<sha>|${ENV}-${SHA}|g" \
    -e "s|${MIGRATION_BASE}|${MIGRATION_JOB}|g" \
    "k8s/$ENV/imports-migrate.yaml" | \
    kubectl -n "$NS" apply -f -
    ```

    ```bash
    kubectl -n "$NS" wait --for=condition=complete \
    "job/$MIGRATION_JOB" --timeout=300s
    kubectl -n "$NS" logs "job/$MIGRATION_JOB"
    ```

    **Ne pas poursuivre si le Job n'est pas terminé avec succès.** Un timeout n'implique pas nécessairement un échec : consulter son état et ses logs avant toute relance.

    ### 6. B — Première installation du nouveau Deployment

    Après succès des migrations :

    ```bash
    sed "s|${ENV}-<sha>|${ENV}-${SHA}|g" "k8s/$ENV/deployment.yaml" | \
    kubectl -n "$NS" apply -f -
    ```

    Cette étape installe le worker, le conteneur d'initialisation et le montage du PVC, sous réserve que le manifeste de l'environnement contienne effectivement ces éléments. Réutiliser également cette étape si la configuration du Deployment change (variables, volumes, ressources, stratégie, etc.).

    ### 7. C — Mises à jour suivantes (image uniquement)

    Réinitialiser le SHA, IMAGE et MIGRATION_JOB à chaque version. Exécuter A si nécessaire, puis :

    ```bash
    kubectl -n "$NS" set image deployment/"$DEPLOY" \
    "$DEPLOY=$IMAGE" \
    "matching-worker=$IMAGE" \
    "prepare-import-directory=$IMAGE"
    ```

    Les trois noms de conteneurs doivent correspondre au Deployment réel. Cette commande ne modifie pas les autres paramètres du manifeste. Si ceux-ci changent, utiliser B plutôt que C.

    ### 8. Vérifications après chaque déploiement

    ```bash
    kubectl -n "$NS" rollout status deployment/"$DEPLOY" --timeout=300s
    kubectl -n "$NS" get pods,pvc
    kubectl -n "$NS" get deployment "$DEPLOY" -o jsonpath='{.spec.template.spec.initContainers[*].image}{"\n"}{.spec.template.spec.containers[*].image}{"\n"}'
    kubectl -n "$NS" logs deployment/"$DEPLOY" -c matching-worker --tail=100
    ```

    Contrôler dans l'interface : accès, campagne publiée, fonctionnement des rapprochements et lancement/suivi d'un import. En PREPROD, tester aussi une interruption et une reprise avec conservation des checkpoints, sans doublons et sans publication partielle. Ne pas effectuer de test destructif en PROD.

    #### Logs d'import en temps réel

    ```bash
    kubectl -n "$NS" logs -f deployment/"$DEPLOY" \
    -c matching-worker --tail=100
    ```

    `Ctrl+C` arrête uniquement le suivi des logs. Si le pod est remplacé, relancer la commande pour suivre le nouveau pod.

    ### 9. En cas d'échec du Job de migration

    ```bash
    kubectl -n "$NS" get job "$MIGRATION_JOB"
    kubectl -n "$NS" logs "job/$MIGRATION_JOB"
    kubectl -n "$NS" describe job "$MIGRATION_JOB"
    ```

    Si `Connection refused` sur le port 5432 : vérifier que le service PostgreSQL correspondant est démarré dans Onyxia, ses endpoints et la connexion réelle depuis l'application. Ne pas changer de base pour contourner l'erreur.

    Une fois la cause corrigée et le Job confirmé en échec (pas en cours), vérifier l'état des migrations éventuellement déjà appliquées, puis supprimer uniquement le Job concerné :

    ```bash
    kubectl -n "$NS" delete job "$MIGRATION_JOB"
    ```

    Reprendre à A. Ne pas supprimer le PVC, la base ou les campagnes. Si le rollout échoue, diagnostiquer le pod et ne pas revenir automatiquement à une ancienne image sans vérifier sa compatibilité avec les migrations déjà appliquées.

    ### 10. Recette synthétique

    | Situation | Ordre des opérations |
    |---|---|
    | Première installation | Variables → contrôles → PVC → A → B → vérifications |
    | Nouvelle image sans migration ni modification de configuration | Variables → contrôles → C → vérifications |
    | Nouvelle image avec migrations | Variables → contrôles → A → C → vérifications |
    | Modification du manifeste Deployment | Variables → contrôles → A si nécessaire → B → vérifications |

    Les imports continuent à être déclenchés depuis l'interface. Le remplacement du pod peut temporairement interrompre le site ; la conservation effective des données et la reprise doivent être validées en PREPROD. Le PVC et PostgreSQL constituent deux dépendances distinctes : ne supprimer ni l'un ni l'autre lors d'une mise à jour.
