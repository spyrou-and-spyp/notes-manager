"""Interface graphique de consultation des notes Markdown (Python 3.10+)."""

import argparse
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from notes_manager import (
    all_notes, find_notes, group_by_tag, load_document, review_order,
)


class NotesApp:
    def __init__(self, root, folder):
        self.root = root
        self.folder = folder
        self.documents = []
        self.visible = []
        self.tag_keys = []
        self.search = tk.StringVar()
        self.folder_text = tk.StringVar()
        self.status = tk.StringVar()
        self.detail_title = tk.StringVar(value='Sélectionner une note')
        self.detail_meta = tk.StringVar()

        root.title('Notes Manager')
        root.geometry('1120x650')
        root.minsize(760, 420)
        self.build_interface()
        self.search.trace_add('write', lambda *_: self.refresh_notes())
        self.reload()

    def build_interface(self):
        toolbar = ttk.Frame(self.root, padding=10)
        toolbar.pack(fill='x')
        ttk.Button(toolbar, text='Choisir le dossier…', command=self.choose_folder).pack(side='left')
        ttk.Button(toolbar, text='Actualiser', command=self.reload).pack(side='left', padx=8)
        ttk.Label(toolbar, textvariable=self.folder_text).pack(side='left', fill='x', expand=True)

        tabs = ttk.Notebook(self.root)
        tabs.pack(fill='both', expand=True, padx=10)
        notes_tab = ttk.Frame(tabs, padding=8)
        todo_tab = ttk.Frame(tabs, padding=8)
        diagnostic_tab = ttk.Frame(tabs, padding=8)
        tabs.add(notes_tab, text='Notes')
        tabs.add(todo_tab, text='TODO')
        tabs.add(diagnostic_tab, text='Diagnostics')

        filters = ttk.Frame(notes_tab)
        filters.pack(fill='x', pady=(0, 8))
        ttk.Label(filters, text='Recherche :').pack(side='left')
        ttk.Entry(filters, textvariable=self.search).pack(side='left', fill='x', expand=True, padx=8)
        ttk.Label(filters, text='Tag :').pack(side='left')
        self.tag_filter = ttk.Combobox(filters, state='readonly', width=22)
        self.tag_filter.pack(side='left', padx=(8, 0))
        self.tag_filter.bind('<<ComboboxSelected>>', lambda _: self.refresh_notes())

        panes = ttk.Panedwindow(notes_tab, orient='horizontal')
        panes.pack(fill='both', expand=True)
        left = ttk.Frame(panes)
        right = ttk.Frame(panes, padding=(12, 0, 0, 0))
        panes.add(left, weight=3)
        panes.add(right, weight=2)

        self.notes_tree = self.make_tree(left, (
            ('title', 'Objet', 220), ('file', 'Fichier', 105),
            ('section', 'Sujet', 100), ('date', 'Relecture', 105),
        ))
        self.notes_tree.bind('<<TreeviewSelect>>', self.show_selected)
        ttk.Label(right, textvariable=self.detail_title, font=('TkDefaultFont', 12, 'bold'), wraplength=350).pack(anchor='w', fill='x')
        ttk.Label(right, textvariable=self.detail_meta, wraplength=350).pack(anchor='w', fill='x', pady=(5, 10))
        self.body = self.make_text(right)
        right.bind('<Configure>', self.resize_detail)

        self.todo_tree = self.make_tree(todo_tab, (
            ('file', 'Fichier', 180), ('task', 'Tâche', 560),
        ))
        self.diagnostics = self.make_text(diagnostic_tab)
        ttk.Label(self.root, textvariable=self.status, padding=10).pack(fill='x')

    @staticmethod
    def make_tree(parent, columns):
        keys = [key for key, _, _ in columns]
        tree = ttk.Treeview(parent, columns=keys, show='headings', selectmode='browse')
        for key, label, width in columns:
            tree.heading(key, text=label)
            tree.column(key, width=width, minwidth=75, anchor='w')
        scroll = ttk.Scrollbar(parent, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True)
        return tree

    @staticmethod
    def make_text(parent):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        text = tk.Text(frame, wrap='word', state='disabled', padx=10, pady=10, width=35)
        scroll = ttk.Scrollbar(frame, orient='vertical', command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        text.pack(fill='both', expand=True)
        return text

    @staticmethod
    def set_text(widget, value):
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', value)
        widget.configure(state='disabled')

    def resize_detail(self, event):
        # Le texte du panneau s'adapte à sa largeur réelle.
        for child in event.widget.winfo_children():
            if isinstance(child, ttk.Label):
                child.configure(wraplength=max(100, event.width - 20))

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self.root, initialdir=self.folder)
        if folder:
            self.folder = Path(folder)
            self.reload()

    def reload(self):
        self.documents = []
        errors = []
        self.folder_text.set(str(self.folder))
        try:
            paths = sorted(self.folder.glob('*.md'))
            if not self.folder.is_dir():
                errors.append('Dossier introuvable.')
            for path in paths:
                try:
                    doc = load_document(path)
                except (OSError, UnicodeError) as exc:
                    errors.append(f'{path.name} : lecture impossible ({exc})')
                    continue
                self.documents.append(doc)
                errors.extend(f'{path.name} — ligne {error}' for error in doc.errors)
        except OSError as exc:
            errors.append(str(exc))

        # Même convention que le terminal : les notes invalides sont exclues.
        self.entries = all_notes(self.documents)
        previous = self.tag_filter.current()
        previous_key = self.tag_keys[previous - 1] if 0 < previous <= len(self.tag_keys) else None
        self.tag_keys = sorted(group_by_tag(self.entries), key=lambda key: (key is None, key or ''))
        labels = ['Tous les tags'] + [key if key is not None else '(Sans tag)' for key in self.tag_keys]
        self.tag_filter.configure(values=labels)
        if previous > 0 and previous_key in self.tag_keys:
            self.tag_filter.current(self.tag_keys.index(previous_key) + 1)
        else:
            self.tag_filter.current(0)
        self.refresh_notes()
        self.todo_tree.delete(*self.todo_tree.get_children())
        for doc in self.documents:
            for _, task in doc.todos:
                self.todo_tree.insert('', 'end', values=(doc.path.name, task))
        self.error_count = len(errors)
        self.set_text(self.diagnostics, '\n'.join(errors) or 'Aucune erreur détectée.')
        self.refresh_status()

    def refresh_notes(self):
        entries = find_notes(self.entries, self.search.get().strip())
        index = self.tag_filter.current()
        if index > 0:
            entries = group_by_tag(entries).get(self.tag_keys[index - 1], [])
        self.visible = review_order(entries)
        self.notes_tree.delete(*self.notes_tree.get_children())
        for index, (doc, note) in enumerate(self.visible):
            self.notes_tree.insert('', 'end', iid=str(index), values=(
                note.title, doc.path.name, note.section, note.reviewed or 'Sans date',
            ))
        if self.visible:
            self.notes_tree.selection_set('0')
            self.notes_tree.focus('0')
        self.show_selected()
        self.refresh_status()

    def refresh_status(self):
        self.status.set(
            f'{len(self.visible)} / {len(self.entries)} note(s) · '
            f'{len(self.documents)} fichier(s) · '
            f'{sum(len(doc.todos) for doc in self.documents)} TODO · '
            f'{getattr(self, "error_count", 0)} erreur(s) de lecture ou de format'
        )

    def show_selected(self, event=None):
        selected = self.notes_tree.selection()
        if not selected:
            self.detail_title.set('Aucune note sélectionnée')
            self.detail_meta.set('')
            self.set_text(self.body, '')
            return
        doc, note = self.visible[int(selected[0])]
        self.detail_title.set(note.title)
        self.detail_meta.set(
            f'{doc.path.name} / {note.section}\n'
            f'Relecture : {note.reviewed or "Sans date"}\n'
            f'Tags : {", ".join(note.tags) or "aucun"}'
        )
        self.set_text(self.body, doc.body(note))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', nargs='?', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    root = tk.Tk()
    NotesApp(root, args.folder.resolve())
    root.mainloop()


if __name__ == '__main__':
    main()
