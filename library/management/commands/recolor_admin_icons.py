from django.core.management.base import BaseCommand, CommandError

from library.admin_theme import IconThemeError, write_icons


class Command(BaseCommand):
    help = "Recolore les icônes de l'admin Django avec la palette de Kodesh (static/css/tokens.css)."

    def handle(self, *args, **options):
        try:
            written = write_icons()
        except IconThemeError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"{len(written)} icônes écrites dans static/admin/img/."))
