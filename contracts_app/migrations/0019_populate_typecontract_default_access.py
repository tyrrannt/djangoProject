from django.db import migrations
from django.db.models import Count


def populate_typecontract_default_access(apps, schema_editor):
    TypeContract = apps.get_model('contracts_app', 'TypeContract')
    Contract = apps.get_model('contracts_app', 'Contract')
    AccessLevel = apps.get_model('customers_app', 'AccessLevel')

    fallback_access = AccessLevel.objects.order_by('-level').first()

    for tc in TypeContract.objects.all():
        if tc.default_access_id is not None:
            continue
        top = (
            Contract.objects.filter(type_of_contract_id=tc.pk, access_id__isnull=False)
            .values('access_id')
            .annotate(cnt=Count('id'))
            .order_by('-cnt', '-access__level')
            .first()
        )
        target_id = top['access_id'] if top else (fallback_access.pk if fallback_access else None)
        if target_id is not None:
            tc.default_access_id = target_id
            tc.save(update_fields=['default_access'])


def reverse_populate(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('contracts_app', '0018_typecontract_default_access_and_contractuseraccess'),
    ]

    operations = [
        migrations.RunPython(populate_typecontract_default_access, reverse_populate),
    ]
