"""Contrôle en lecture seule des sections NOTES d'un fichier Markdown."""

import argparse
import re
from collections import defaultdict
from pathlib import Path


HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
NOTES_SECTION = re.compile(r"NOTES(?:\s+-\s+\S.*)?", re.IGNORECASE)
VERSION = re.compile(r"[1-9][0-9]*")
TAG = re.compile(r"@[a-z0-9]+(?:-[a-z0-9]+)*")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def check_metadata(text, line, report):
    """Contrôle les métadonnées et indexe les versions et tags valides."""
    match = re.match(r"^\[([^\]]*)\](.*)$", text)
    if match:
        version, rest = match.groups()
        if VERSION.fullmatch(version):
            report["versions"][int(version)].append(line)
        else:
            report["errors"][line].append("Version incorrecte : " + repr(version))
        if rest and not rest[0].isspace():
            report["errors"][line].append("Espace manquant après la version.")
        text = rest.strip()
    else:
        message = "Version incorrecte." if text.startswith("[") else "Version manquante."
        report["errors"][line].append(message)
        if text.startswith("["):
            return  # Impossible d'isoler proprement la liste de tags.

    if not text:
        report["untagged"].append(line)
        return

    seen = set()
    for tag in map(str.strip, text.split(",")):
        if not TAG.fullmatch(tag):
            report["errors"][line].append("Tag incorrect : " + repr(tag))
        elif tag in seen:
            report["errors"][line].append("Tag en double : " + tag)
        else:
            seen.add(tag)
            report["tags"][tag].append(line)


def check_notes(text):
    """Analyse les lignes du fichier sans effectuer d'écriture."""
    report = {
        "sections": [], "notes": [], "untagged": [],
        "versions": defaultdict(list), "tags": defaultdict(list),
        "errors": defaultdict(list),
    }
    in_notes = False
    note_start = None
    fence = None

    for number, line in enumerate(text.splitlines(), start=1):
        # Les titres dans les blocs de code ne sont pas des titres de notes.
        marker = FENCE.match(line)
        if fence is not None:
            if (marker and marker[1][0] == fence[0][0]
                    and len(marker[1]) >= len(fence[0])
                    and not marker[2].strip()):
                fence = None
            continue
        if marker:
            fence = (marker[1], number)
            if in_notes and note_start is None:
                report["errors"][number].append("Bloc de code hors d'une note.")
            continue

        heading = HEADING.match(line)
        level = len(heading[1]) if heading else 0
        title = (heading[2] or "").strip() if heading else ""

        if level == 1:
            if note_start is not None:
                report["errors"][note_start].append("Note sans ligne finale ###.")
            note_start = None
            in_notes = bool(NOTES_SECTION.fullmatch(title))
            if in_notes:
                report["sections"].append(number)
        elif not in_notes:
            continue
        elif level == 2:
            if note_start is not None:
                report["errors"][note_start].append("Note sans ligne finale ###.")
            note_start = number
            report["notes"].append(number)
            if not title:
                report["errors"][number].append("Titre de note manquant.")
        elif level == 3:
            if note_start is None:
                report["errors"][number].append("Métadonnées sans note ouverte.")
            else:
                check_metadata(title, number, report)
                note_start = None
        elif line.strip() and note_start is None:
            report["errors"][number].append("Contenu hors d'une note.")

    if fence is not None and in_notes:
        report["errors"][fence[1]].append("Bloc de code non fermé.")
    if note_start is not None:
        report["errors"][note_start].append("Note sans ligne finale ###.")
    return report


def print_count(label, lines, count=None):
    """Affiche un compteur et les lignes correspondantes."""
    lines = sorted(set(lines))
    total = len(lines) if count is None else count
    print(f"{label:<28} {total:>4}  {lines}")


def print_report(path, report):
    print(f"FICHIER : {path}")
    print("\nCONTRÔLE")
    print_count("Sections NOTES", report["sections"])
    print_count("Notes analysées", report["notes"])
    print_count("Erreurs (lignes)", report["errors"])

    print("\nVERSIONS (nombre de notes)")
    for version, lines in sorted(report["versions"].items()):
        print_count(f"[{version}]", lines)
    if not report["versions"]:
        print("Aucune version valide.")

    print("\nTAGS (nombre de notes)")
    for tag, lines in sorted(report["tags"].items()):
        print_count(tag, lines)
    if not report["tags"]:
        print("Aucun tag valide.")

    print("\nSYNTHÈSE")
    for key, label in (("versions", "Versions distinctes"),
                       ("tags", "Tags distincts")):
        index = report[key]
        all_lines = [line for lines in index.values() for line in lines]
        print_count(label, all_lines, count=len(index))
    print_count("Notes sans tag", report["untagged"])

    if report["errors"]:
        print("\nERREURS")
        for line, messages in sorted(report["errors"].items()):
            print(f"Ligne {line} : {' '.join(messages)}")
    print("\nAucune modification du fichier.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fichier", type=Path, help="Fichier Markdown à contrôler")
    args = parser.parse_args()
    try:
        text = args.fichier.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        parser.exit(2, f"Lecture impossible : {error}\n")

    report = check_notes(text)
    print_report(args.fichier, report)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
