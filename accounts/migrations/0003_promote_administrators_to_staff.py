from django.db import migrations


def promote_administrators(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.using(schema_editor.connection.alias).filter(
        role="admin",
        is_staff=False,
    ).update(is_staff=True)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_beekeeperprofile_public_name_visible"),
    ]

    operations = [
        migrations.RunPython(promote_administrators, migrations.RunPython.noop),
    ]
