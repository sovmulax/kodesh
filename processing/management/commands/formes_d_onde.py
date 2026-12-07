"""Calcule la forme d'onde des fichiers déposés avant qu'elle n'existe (ou de tous, avec --tous)."""
from django.core.management.base import BaseCommand

from processing.tasks import waveform_of
from productions.models import SourceFile


class Command(BaseCommand):
    help = "Calcule la forme d'onde des fichiers sources qui n'en ont pas."

    def add_arguments(self, parser):
        parser.add_argument("--tous", action="store_true", help="Recalcule aussi celles qui existent.")

    def handle(self, *args, tous=False, **options):
        sources = SourceFile.objects.all() if tous else SourceFile.objects.filter(waveform=[])
        done = 0
        for source in sources.iterator():
            source.waveform = waveform_of(source)
            source.save(update_fields=["waveform"])
            done += bool(source.waveform)
            self.stdout.write(f"{source.original_name} : {len(source.waveform)} points")
        self.stdout.write(self.style.SUCCESS(f"{done} forme(s) d'onde calculée(s)."))
