"""Rejoue le formulaire final sur la copie jetable, puis annule ce rejeu."""
from pathlib import Path
recipe_source=Path(__file__).with_name('recipe_confirmed_atlas.py').read_text(encoding='utf-8')
exec(recipe_source.split('from django.db import connection')[0])
from django.db import transaction
from reconciliation.revision import reopen_review
from reconciliation.review import decide
actor=next(u for u in User.objects.filter(is_active=True) if u.is_global_admin)
with transaction.atomic():
    for atlas_source in ('1939341','1939339'):
        review=line(atlas_source)
        reopen_review(review.pk,actor,version=review.version,group_version=review.group.version,
            source=signature(review),comment='Rejeu isolé du parcours final',correction_action='KEEP')
        review=line(atlas_source)
        decide(review.pk,actor,state='DRAFT',values=review.values,manual_refs=[],comment='',
            expected_version=review.version,expected_group_version=review.group.version,
            expected_source=signature(review))
    exec('from django.db import connection'+recipe_source.split('from django.db import connection',1)[1])
    transaction.set_rollback(True)
print('Rejeu du code final réussi ; révisions et nouvelles décisions de ce rejeu annulées.')
