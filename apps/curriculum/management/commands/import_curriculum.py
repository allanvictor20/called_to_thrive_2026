from django.core.management.base import BaseCommand, CommandError

from apps.curriculum.importer import ManifestError, import_manifest


class Command(BaseCommand):
    help = "Import a reviewed curriculum manifest (JSON). Use --publish only after curriculum-owner sign-off."

    def add_arguments(self, parser):
        parser.add_argument("manifest")
        parser.add_argument("--publish", action="store_true", help="Publish (freeze) the version after import.")
        parser.add_argument("--code", help="Override the version code, e.g. for a second version.")
        parser.add_argument("--skip-existing", action="store_true",
                            help="Do nothing if this version is already imported (for automatic deploys).")

    def handle(self, manifest, publish, code, skip_existing, **options):
        if skip_existing:
            import json
            from pathlib import Path

            from apps.curriculum.models import CurriculumVersion

            wanted = code or json.loads(Path(manifest).read_text(encoding="utf-8")).get("code")
            if CurriculumVersion.objects.filter(code=wanted).exists():
                self.stdout.write(f"{wanted} is already imported; nothing to do.")
                return
        try:
            version = import_manifest(manifest, publish=publish, code_override=code)
        except ManifestError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Imported {version.code}: {version.lessons.count()} lessons, status {version.status}."
        ))
