"""Gestion interactive de notes Markdown. Python 3.10+, sans dépendance.

Usage : python notes_manager.py [dossier_des_notes]
Par défaut, le dossier est celui du script (sans parcours récursif).
"""

import argparse
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


HEADING = re.compile(r'^ {0,3}(#{1,6})[ \t]+(.+?)\s*$')
NOTES_SECTION = re.compile(r'NOTES\s+-\s+(.+)')
METADATA = re.compile(
    r'(?:(\d{4}-\d{2}-\d{2}|DateDeRelecture)\s*)?'
    r'(?:\[([^\[\]]*)\])?'
)
BULLET = re.compile(r'^\s*[-+*]\s+(.+)$')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')


@dataclass
class Note:
    section: str
    title: str
    start: int
    end: int
    metadata: int | None = None
    reviewed: date | None = None
    tags: list[str] = field(default_factory=list)


@dataclass
class Document:
    path: Path
    lines: list[str]
    newline: str = '\n'
    notes: list[Note] = field(default_factory=list)
    todos: list[tuple[int, str]] = field(default_factory=list)
    sections: list[tuple[str, int, int]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def body(self, note):
        end = note.metadata if note.metadata is not None else note.end
        return ''.join(self.lines[note.start + 1:end]).strip('\r\n')


def parse_tags(value):
    if not value.strip():
        return []
    tags = [tag.strip() for tag in value.split(',')]
    if any(not tag or '[' in tag or ']' in tag or '\n' in tag for tag in tags):
        raise ValueError('Tags invalides : utiliser des mots séparés par des virgules.')
    if len({tag.casefold() for tag in tags}) != len(tags):
        raise ValueError('Tags en double.')
    return tags


def parse_metadata(value):
    match = METADATA.fullmatch(value)
    if not match or not value.strip():
        raise ValueError('Métadonnées attendues : AAAA-MM-JJ [tag1, tag2].')
    raw_date, raw_tags = match.groups()
    reviewed = None if raw_date in (None, 'DateDeRelecture') else date.fromisoformat(raw_date)
    return reviewed, parse_tags(raw_tags or '')


def parse_document(path, text):
    """Analyse sans modifier le fichier. Les indices de lignes commencent à zéro."""
    newline = '\r\n' if '\r\n' in text else '\n'
    doc = Document(path, text.splitlines(keepends=True), newline)
    section = None
    section_start = None
    mode = None
    note = None
    fence = None

    def error(index, message):
        doc.errors.append(f'{index + 1}: {message}')

    def finish_note(index):
        nonlocal note
        if note is not None:
            note.end = index
            doc.notes.append(note)
            note = None

    def finish_section(index):
        if mode == 'notes':
            doc.sections.append((section, section_start, index))

    for index, raw in enumerate(doc.lines):
        line = raw.rstrip('\r\n')
        marker = FENCE.match(line)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            if mode == 'notes' and (note is None or note.metadata is not None):
                error(index, 'Bloc de code hors du contenu de la note.')
            elif mode == 'todo':
                error(index, 'Une section TODO doit contenir une liste.')
            fence = marker[1]
            continue

        heading = HEADING.match(line)
        level = len(heading[1]) if heading else 0
        title = heading[2].strip() if heading else ''

        if re.match(r'^ {0,3}#(?:NOTES|TODO)(?:\s|$)', line):
            error(index, 'Espace manquant après # dans le titre de section.')

        if level == 1:
            finish_note(index)
            finish_section(index)
            match = NOTES_SECTION.fullmatch(title)
            section_start = index
            if title == 'TODO':
                mode = 'todo'
            elif match and match[1].strip():
                mode, section = 'notes', match[1].strip()
            elif title == 'NOTES' or title.startswith('NOTES -'):
                mode = None
                error(index, 'Titre attendu : # NOTES - sujet.')
            else:
                mode = None
            continue

        if mode == 'todo':
            if not line.strip():
                continue
            bullet = BULLET.match(line)
            if bullet and bullet[1].strip():
                doc.todos.append((index, bullet[1].strip()))
            else:
                error(index, 'Élément TODO attendu sous forme de liste (- tâche).')
        elif mode == 'notes':
            if level == 2:
                finish_note(index)
                if not title:
                    error(index, 'Titre de note vide.')
                note = Note(section, title, index, len(doc.lines))
            elif level == 3:
                if note is None:
                    error(index, 'Métadonnées sans note.')
                elif note.metadata is not None:
                    error(index, 'Plusieurs lignes de métadonnées pour cette note.')
                else:
                    note.metadata = index
                    try:
                        note.reviewed, note.tags = parse_metadata(title)
                    except ValueError as exc:
                        error(index, str(exc))
            elif line.strip():
                if note is None:
                    error(index, 'Contenu sans titre de note (##).')
                elif note.metadata is not None:
                    error(index, 'Contenu placé après les métadonnées.')
                elif level > 3:
                    error(index, 'Utiliser uniquement les niveaux #, ## et ### hors blocs de code.')
                elif re.match(r'^ {0,3}#{1,6}(?:$|[^# \t])', line):
                    error(index, 'Titre Markdown mal formé (espace manquant).')

    if fence and mode in ('notes', 'todo'):
        error(max(0, len(doc.lines) - 1), 'Bloc de code non fermé.')
    finish_note(len(doc.lines))
    finish_section(len(doc.lines))
    return doc


def load_document(path):
    with path.open(encoding='utf-8-sig', newline='') as source:
        return parse_document(path, source.read())


def load_documents(folder):
    docs = []
    for path in sorted(folder.glob('*.md')):
        try:
            docs.append(load_document(path))
        except (OSError, UnicodeError) as exc:
            print(f'{path.name} : lecture impossible ({exc}).')
    return docs


def save_document(doc, lines):
    """Vérifie le résultat avant une écriture atomique, limitée au fichier visé."""
    if doc.path.is_symlink():
        raise ValueError('Modification des liens symboliques non autorisée.')
    text = ''.join(lines)
    updated = parse_document(doc.path, text)
    if updated.errors:
        raise ValueError('Modification annulée : ' + '; '.join(updated.errors))
    if doc.path.exists():
        current = load_document(doc.path)
        if current.lines != doc.lines:
            raise ValueError('Le fichier a changé depuis sa lecture. Recommencer.')
        # Conserver le BOM UTF-8 éventuel.
        bom = doc.path.read_bytes().startswith(b'\xef\xbb\xbf')
        mode = doc.path.stat().st_mode
    else:
        if doc.lines:
            raise ValueError('Le fichier a disparu depuis sa lecture.')
        bom, mode = False, None
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=doc.path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(text.encode('utf-8-sig' if bom else 'utf-8'))
        if mode is not None:
            os.chmod(temp_path, mode & 0o777)
        os.replace(temp_path, doc.path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return updated


def metadata_line(reviewed, tags, newline='\n'):
    value = reviewed.isoformat() if reviewed else 'DateDeRelecture'
    return f'### {value} [{", ".join(tags)}]{newline}'


def insert_lines(lines, index, added, newline):
    """Évite de coller deux lignes lorsque le fichier n'a pas de fin de ligne."""
    if index and not lines[index - 1].endswith(('\n', '\r')):
        lines[index - 1] += newline
    lines[index:index] = added


def initialize_dates(doc, today):
    if doc.errors:
        return 0
    lines = doc.lines.copy()
    count = 0
    for note in reversed(doc.notes):
        if note.reviewed is not None:
            continue
        line = metadata_line(today, note.tags, doc.newline)
        if note.metadata is not None:
            lines[note.metadata] = line
        else:
            index = note.end
            while index > note.start + 1 and not lines[index - 1].strip():
                index -= 1
            added = [line]
            if index < len(lines) and lines[index].strip():
                added.append(doc.newline)
            insert_lines(lines, index, added, doc.newline)
        count += 1
    if count:
        save_document(doc, lines)
    return count


def update_note(doc, note, *, title=None, body=None, reviewed=None, tags=None):
    """Ne modifie que la note sélectionnée ; conserve les autres lignes."""
    if doc.errors:
        raise ValueError('Corriger les erreurs du fichier avant de le modifier.')
    lines = doc.lines.copy()
    nl = doc.newline
    new_date = reviewed if reviewed is not None else note.reviewed
    new_tags = note.tags if tags is None else tags
    if title is not None:
        validate_title(title)
        lines[note.start] = f'## {title}{nl}'
    if body is not None:
        validate_body(body)
        end = note.metadata if note.metadata is not None else note.end
        content = body.strip('\r\n')
        replacement = [line + nl for line in content.splitlines()] if content else []
        lines[note.start + 1:end] = replacement
        shift = len(replacement) - (end - note.start - 1)
    else:
        shift = 0
    if note.metadata is not None:
        lines[note.metadata + shift] = metadata_line(new_date, new_tags, nl)
    else:
        index = note.end + shift
        while index > note.start + 1 and not lines[index - 1].strip():
            index -= 1
        added = [metadata_line(new_date, new_tags, nl)]
        if index < len(lines) and lines[index].strip():
            added.append(nl)
        insert_lines(lines, index, added, nl)
    return save_document(doc, lines)


def validate_title(title):
    if not title.strip() or '\n' in title or '\r' in title:
        raise ValueError('Un titre non vide sur une seule ligne est requis.')


def validate_body(body):
    # Tester dans une note isolée empêche de créer une autre note par accident.
    probe = parse_document(Path('test.md'),
                           '# NOTES - test\n## test\n' + body + '\n### DateDeRelecture []\n')
    if probe.errors or len(probe.notes) != 1 or len(probe.sections) != 1 or probe.notes[0].metadata is None or probe.notes[0].metadata != len(probe.lines) - 1:
        raise ValueError('Contenu invalide : titres structurels interdits hors blocs de code.')


def create_note(doc, section, title, body, tags, today):
    if doc.errors:
        raise ValueError('Corriger les erreurs du fichier avant de le modifier.')
    validate_title(section)
    validate_title(title)
    validate_body(body)
    lines = doc.lines.copy()
    nl = doc.newline
    positions = [end for name, _, end in doc.sections if name == section]
    if len(positions) > 1:
        raise ValueError('Plusieurs sections portent ce nom ; choisir un nom unique.')
    index = positions[0] if positions else len(lines)
    added = []
    if index and lines[index - 1].strip():
        added.append(nl)
    if not positions:
        added += [f'# NOTES - {section}{nl}', nl]
    added += [f'## {title}{nl}']
    added += [line + nl for line in body.strip('\r\n').splitlines()]
    added += [metadata_line(today, tags, nl), nl]
    insert_lines(lines, index, added, nl)
    probe = parse_document(doc.path, ''.join(lines))
    if len(probe.notes) != len(doc.notes) + 1:
        raise ValueError('Impossible de créer la note : vérifier notamment les blocs de code non fermés.')
    return save_document(doc, lines)


def all_notes(docs):
    # Les fichiers invalides restent lisibles mais sont exclus des actions d'édition.
    return [(doc, note) for doc in docs if not doc.errors for note in doc.notes]


def review_order(entries):
    return sorted(entries, key=lambda pair: (pair[1].reviewed or date.min,
                                             pair[0].path.name.casefold(), pair[1].start))


def find_notes(entries, query):
    query = query.casefold()
    return [(doc, note) for doc, note in entries if query in ' '.join(
        [doc.path.stem, note.section, note.title, doc.body(note), *note.tags]).casefold()]


def group_by_tag(entries):
    groups = {}
    for doc, note in entries:
        for tag in note.tags or [None]:
            key = tag.casefold() if tag else None
            groups.setdefault(key, []).append((doc, note))
    return groups


def describe(doc, note):
    return f'{doc.path.name} / {note.section} / {note.title} — {note.reviewed or "sans date"}'


def show_note(doc, note):
    print('\n' + describe(doc, note))
    print(doc.body(note) or '(note vide)')
    print('Tags : ' + (', '.join(note.tags) or 'aucun'))


def choose(items, label):
    if not items:
        print('Aucun élément.')
        return None
    for index, item in enumerate(items, 1):
        print(f'{index}. {label(item)}')
    while True:
        value = input('Numéro (Entrée pour annuler) : ').strip()
        if not value:
            return None
        if value.isdecimal() and 1 <= int(value) <= len(items):
            return items[int(value) - 1]
        print('Choix invalide.')


def read_body():
    print('Saisir le contenu Markdown. Terminer par une ligne .fin')
    lines = []
    while (line := input()) != '.fin':
        lines.append(line)
    return '\n'.join(lines)


def read_tags(prompt='Tags (séparés par des virgules) : '):
    return parse_tags(input(prompt).strip())


def check_documents(docs):
    if not docs:
        print('Aucun fichier Markdown.')
    for doc in docs:
        if doc.errors:
            print(f'{doc.path.name} : erreurs (aucune modification)')
            for error in doc.errors:
                print('  Ligne ' + error)
        else:
            count = initialize_dates(doc, date.today())
            print(f'{doc.path.name} : {len(doc.notes)} note(s), {len(doc.todos)} TODO, {count} date(s) ajoutée(s).')


def show_todos(docs):
    count = 0
    for doc in docs:
        if doc.todos:
            print('\n' + doc.path.name)
            for _, task in doc.todos:
                print('- ' + task)
                count += 1
    if not count:
        print('Aucune tâche.')


def review_notes(entries):
    # Recharger après chaque édition : les indices des notes suivantes peuvent bouger.
    ordered = review_order(entries)
    if not ordered:
        print('Aucune note à relire.')
    for original, note in ordered:
        current = load_document(original.path)
        # L'ordre ordinal reste stable car cette action ne crée ni ne supprime de note.
        index = original.notes.index(note)
        if current.errors or index >= len(current.notes):
            print(f'{original.path.name} : fichier invalide ou modifié, note ignorée.')
            continue
        selected = current.notes[index]
        if (selected.section, selected.title, current.body(selected)) != (note.section, note.title, original.body(note)):
            print('Note modifiée depuis le début de la revue, ignorée.')
            continue
        show_note(current, selected)
        action = input('[r] Relue, [Entrée] passer, [q] quitter : ').strip().lower()
        if action == 'q':
            break
        if action == 'r':
            update_note(current, selected, reviewed=date.today())


def add_note_menu(folder):
    name = input('Nom du fichier Markdown (existant ou nouveau) : ').strip()
    if not name:
        return
    if '/' in name or '\\' in name or name in ('.', '..'):
        raise ValueError('Saisir uniquement un nom de fichier, sans chemin.')
    if not name.endswith('.md'):
        name += '.md'
    path = folder / name
    doc = load_document(path) if path.exists() else parse_document(path, '')
    if doc.sections:
        print('Sections existantes : ' + ', '.join(name for name, _, _ in doc.sections))
    section = input('Sujet (existant ou nouveau) : ').strip()
    title = input('Objet de la note : ').strip()
    validate_title(section)
    validate_title(title)
    body = read_body()
    tags = read_tags()
    create_note(doc, section, title, body, tags, date.today())
    print('Note créée.')


def edit_note_menu(entries):
    selection = choose(entries, lambda pair: describe(*pair))
    if selection is None:
        return
    doc, note = selection
    show_note(doc, note)
    title = input('Nouveau titre (Entrée pour conserver) : ').strip() or None
    body = read_body() if input('Remplacer le contenu ? [o/N] : ').strip().lower() == 'o' else None
    update_note(doc, note, title=title, body=body)
    print('Note modifiée.')


def tags_menu(entries):
    selection = choose(entries, lambda pair: describe(*pair))
    if selection is None:
        return
    doc, note = selection
    show_note(doc, note)
    tags = read_tags('Nouvelle liste complète de tags (vide = aucun) : ')
    update_note(doc, note, tags=tags)
    print('Tags enregistrés.')


MENU = '''
1. Contrôler les fichiers et compléter les dates
2. Afficher toutes les TODO
3. Relire les notes (les plus anciennes d'abord)
4. Modifier les tags d'une note
5. Afficher les notes par tag
6. Créer une note
7. Modifier une note
8. Rechercher une note
0. Quitter
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', nargs='?', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    folder = args.folder.resolve()
    if not folder.is_dir():
        parser.error(f'Dossier introuvable : {folder}')
    print(f'Dossier des notes : {folder}')
    while True:
        try:
            print(MENU)
            action = input('Choix : ').strip()
            if action == '0':
                return
            docs = load_documents(folder)
            entries = all_notes(docs)
            if action not in ('1', '2') and any(doc.errors for doc in docs):
                print('Fichiers invalides exclus des vues de notes ; option 1 pour le diagnostic.')
            if action == '1':
                check_documents(docs)
            elif action == '2':
                show_todos(docs)
            elif action == '3':
                review_notes(entries)
            elif action == '4':
                tags_menu(entries)
            elif action == '5':
                groups = group_by_tag(entries)
                if not groups:
                    print('Aucune note.')
                for tag in sorted(groups, key=lambda key: key or ''):
                    print('\n# ' + (tag or 'Sans tag'))
                    for doc, note in groups[tag]:
                        print('- ' + describe(doc, note))
            elif action == '6':
                add_note_menu(folder)
            elif action == '7':
                edit_note_menu(entries)
            elif action == '8':
                query = input('Mot-clé : ').strip()
                if query:
                    result = choose(find_notes(entries, query), lambda pair: describe(*pair))
                    if result:
                        show_note(*result)
            else:
                print('Choix inconnu.')
        except (OSError, UnicodeError, ValueError) as exc:
            print(f'Erreur : {exc}')
        except (EOFError, KeyboardInterrupt):
            print('\nFin du programme.')
            return


if __name__ == '__main__':
    main()
