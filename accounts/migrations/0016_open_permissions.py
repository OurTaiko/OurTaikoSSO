from django.db import migrations

OPEN = ("allow_game", "allow_account_tokens", "allow_profiles", "allow_web")


def allow(apps, schema_editor):
    """Undoing this gives the columns back to code that refuses applications without them."""
    access = apps.get_model("accounts", "ApplicationAccess").objects.using(schema_editor.connection.alias)
    access.filter(application__client_type="confidential").update(**dict.fromkeys(OPEN, True))


class Migration(migrations.Migration):
    """Every confidential application that is on may do these. Release the code first, then run
    this: the code before it cannot do without the columns."""

    dependencies = [("accounts", "0015_service_mail")]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, allow),
        *(migrations.RemoveField(model_name="applicationaccess", name=name) for name in OPEN),
    ]
