"""Use a maintained company profile and retrieve traceable sections from its policies."""
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import json
import re
import unicodedata

from flow_model import SUBJECTS, field


def normalized(text):
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', unicodedata.normalize('NFKC', text)).casefold()


def read_profile(path):
    if not path.is_file():
        return {"name": "", "version": "", "roles": [], "rules": [], "documents": []}
    raw = json.loads(path.read_text(encoding='utf-8-sig'))
    roles = []
    for row in raw.get('roles', []):
        name, subject = field(row.get('name'), 100), row.get('subject')
        if name and subject in SUBJECTS:
            roles.append({"name": name, "subject": subject, "level": field(row.get('level'), 60),
                          "aliases": [field(x, 100) for x in row.get('aliases', []) if x]})
    documents = []
    for row in raw.get('documents', []):
        target = (path.parent / row['file']).resolve()
        if target.suffix.lower() == '.pdf':
            documents.append({"name": field(row.get('name')) or target.stem,
                              "level": field(row.get('level'), 60), "path": target})
    rules = [{key:field(row.get(key), 300) for key in ('name', 'guidance', 'reference')}
             for row in raw.get('rules', []) if row.get('name') and row.get('guidance')]
    return {"name": field(raw.get('name')), "version": field(raw.get('version'), 100),
            "roles": roles, "rules": rules, "documents": documents}


def profile_summary(profile):
    return {**profile, 'documents': [dict(name=d['name'], level=d['level'], available=d['path'].is_file())
                                     for d in profile['documents']]}


def role_resolver(roles):
    choices = defaultdict(list)
    for row in roles:
        for term in {row['name'], *row['aliases']}:
            if term:
                choices[normalized(term)].append(row)

    def resolve(subject, role):
        if not role:
            return subject, role, []
        term = normalized(role)
        rows = choices[term]
        exact = [r for r in rows if normalized(r['name']) == term]
        scoped = [r for r in rows if r['subject'] == subject]
        match = exact or scoped or rows
        if len(match) == 1:
            row = match[0]
            return row['subject'], row['name'], []
        if len(match) > 1:
            return subject, role, sorted({r['name'] for r in match})
        return subject, role, []

    return resolve


@dataclass(frozen=True)
class Section:
    title: str
    parents: tuple
    first: int
    last: int
    text: str = ''
    label: str = ''


def page_text(page):
    lines = (page.extract_text() or '').splitlines()
    repeats = Counter(line.strip() for line in lines if len(line.strip()) >= 10)
    return '\n'.join(line for line in lines if repeats[line.strip()] < 3).strip()


def attachment_names(reader, entries):
    names = {}
    for i, (title, _, start) in enumerate(entries[:-1]):
        if not title.startswith('附件清单'):
            continue
        stop = min(entries[i+1][2], start + 8)
        for index in range(max(0, start-4), max(start+1, stop)):
            content = page_text(reader.pages[index])
            if '表单、台账名称' not in content:
                continue
            for number, name in re.findall(r'^\s*(\d{1,3})[ \t]+([^\n]+)$', content, flags=re.M):
                if len(name.strip()) >= 4:
                    names.setdefault(number, name.strip())
    return names


@lru_cache(maxsize=24)
def pdf_sections(path, size, modified):
    from pypdf import PdfReader
    with path.open('rb') as stream:
        reader = PdfReader(stream)
        pages = len(reader.pages)
        entries = []

        def visit(nodes, parents=()):
            parent = parents
            for node in nodes:
                if isinstance(node, list):
                    visit(node, parent)
                    continue
                title = ' '.join(str(node.title).split())
                index = reader.get_destination_page_number(node)
                if title and index is not None and 0 <= index < pages:
                    entries.append((title, parents, index))
                    parent = (*parents, title)

        visit(reader.outline)
        if entries:
            names = attachment_names(reader, entries)
            return tuple(Section(title, parents, start,
                                 max(start, entries[i+1][2]) if i+1 < len(entries) else pages-1,
                                 label=names.get(title.removeprefix('附件').strip(), '') if title.startswith('附件') else '')
                         for i, (title, parents, start) in enumerate(entries))
        sections = []
        for index, page in enumerate(reader.pages):
            content = page_text(page)
            if content:
                sections.append(Section(f'正文第 {index+1} 页', (), index, index, content))
        return tuple(sections)


def sections_for(path):
    stat = path.stat()
    return pdf_sections(path, stat.st_size, stat.st_mtime_ns)


def excerpt(content, anchor, limit):
    if len(content) <= limit:
        return content
    match = re.search(re.escape(anchor), content, re.I) if anchor else None
    start = max(0, match.start() - 100) if match else 0
    return ('…\n' if start else '') + content[start:start+limit].strip() + '\n…'


def query_terms(value):
    value = unicodedata.normalize('NFKC', value)
    attachments = re.findall(r'附件\s*\d{1,3}(?!\d)', value)
    words = re.findall(r'[A-Za-z][A-Za-z0-9]+|\d+(?:\.\d+){1,4}|[\u4e00-\u9fff]{2,}', value)
    return list(dict.fromkeys(x for x in [*attachments, *words] if x not in {'流程', '管理', '业务', '项目', '运营', '梳理', '附件'}))[:36]


def score(section, terms, scope=()):
    title = normalized(section.title)
    heading = title + normalized(section.label)
    parents = normalized(' '.join(section.parents))
    content = normalized(section.text)
    points = 0
    for word in terms:
        key = normalized(word)
        if not key:
            continue
        if re.fullmatch(r'附件\d+', key):
            points += 60 if title == key else 0
        elif '.' in word and word[0].isdigit():
            prefix = r'^\s*(?:§\s*)?' + re.escape(word) + r'(?![\d.])'
            points += 60 if re.search(prefix, section.title) else 0
        elif key in heading:
            points += 12 + min(len(key), 12)
        elif len(key) >= 4 and title.strip('0123456789') in key and len(title.strip('0123456789')) >= 4:
            points += 13
        elif key in content:
            points += 7
        else:
            fragments = {key[i:i+2] for i in range(len(key)-1)} - {'管理', '业务', '项目', '流程', '工作'}
            points += min(8, sum(fragment in heading for fragment in fragments) * 2)
    return points + min(18, sum(6 for word in scope if normalized(word) in parents + heading)) if points else 0


def load_sections(documents):
    sources, unavailable = [], []
    for doc in documents:
        try:
            sections = sections_for(doc['path'])
        except (OSError, ImportError, ValueError, RecursionError):
            sections = ()
        except Exception as error:
            from pypdf.errors import PdfReadError
            if not isinstance(error, PdfReadError):
                raise
            sections = ()
        if sections:
            sources.extend((doc, section) for section in sections)
        else:
            unavailable.append(doc['name'])
    return sources, unavailable


def find_evidence(profile, groups, focus, materials, project_name=''):
    """Gather results for the selected topic and for each named, accepted L2."""
    uploaded_pdfs = [dict(name=m['name'], level='本项目资料', path=m['path']) for m in materials if m.get('path')]
    sources, unavailable = load_sections([*uploaded_pdfs, *profile['documents']])
    evidence, coverage, used, readers = [], [], set(), {}
    scopes = [(g, query_terms(g['name'])) for g in groups if g['name']]
    scope_text = normalized(project_name + ' ' + focus)
    business_terms = list(dict.fromkeys(term for row in profile['roles'] if row['level'] == '事业部'
                                        for term in [row['name'].removesuffix('事业部'), *row['aliases']]
                                        if len(term) >= 2 and normalized(term) in scope_text))
    allowance = min(1700, max(300, 72_000 // (len(scopes) * 2 + 12)))
    with ExitStack() as stack:
        def include(doc, section, target, relation=''):
            identity = (doc['path'], section.title, section.first)
            if identity in used:
                existing = next(item for item in evidence if item['_key'] == identity)
                if target and target not in existing['目录']:
                    existing['目录'].append(target)
                return
            used.add(identity)
            last = min(section.last, section.first + 1)
            if section.text:
                content = section.text
            else:
                if doc['path'] not in readers:
                    from pypdf import PdfReader
                    readers[doc['path']] = PdfReader(stack.enter_context(doc['path'].open('rb')))
                pages = readers[doc['path']].pages
                content = '\n'.join(page_text(pages[index]) for index in range(section.first, last+1))
            anchor = re.sub(r'^(?:\d+(?:\.\d+)*|第[一二三四五六七八九十]+章)\s*', '', section.title)
            if not content.strip() and doc['name'] not in unavailable:
                unavailable.append(doc['name'])
            title = ' · '.join(filter(None, (section.title, section.label)))
            evidence.append({'_key': identity, '文件': doc['name'], '适用层级': doc['level'],
                             '章节': ' › '.join((*section.parents, title)), '页码': [section.first+1, last+1],
                             '目录': [target] if target else [], '关联': relation, '摘录': excerpt(content, anchor, allowance)})

        def ranked(terms, scope=()):
            candidates = [(score(section, terms, scope), doc, section) for doc, section in sources]
            seen_pages = set()
            results = []
            for points, doc, section in sorted(candidates, key=lambda c: c[0], reverse=True):
                if points < 4:
                    break
                page = (doc['path'], section.first)
                if page not in seen_pages:
                    results.append((points, doc, section))
                    seen_pages.add(page)
            return results

        terms = query_terms(focus)
        if terms:
            for _, doc, section in ranked(terms, terms + business_terms)[:6]:
                include(doc, section, '', '本次范围')
        for group, words in scopes:
            target = f"{group['code']} {group['name']}".strip()
            matches = ranked(words, query_terms(group['l1']) + business_terms)
            coverage.append({'目录': target, '覆盖方式': group['coverage'], '有章节线索': any(c[0] >= 7 for c in matches)})
            for _, doc, section in matches[:2]:
                include(doc, section, target)

        direct = [(item['_key'][0], item['摘录'], item['目录']) for item in evidence]
        related = []
        for path, content, targets in direct:
            if len(related) >= 8:
                break
            refs = re.findall(r'附件\s*(\d{1,3})(?!\d)|([\u4e00-\u9fff]{2,12}管理)篇', content)
            for number, chapter in refs:
                for doc, section in sources:
                    if doc['path'] != path:
                        continue
                    title = normalized(section.title)
                    match = title == f'附件{number}' if number else (not section.parents and title.endswith(chapter))
                    key = (path, section.title, section.first)
                    if match and key not in used and key not in related and len(related) < 8:
                        related.append(key)
                        for target in targets or ['']:
                            include(doc, section, target, '正文引用')

    for item in evidence:
        del item['_key']
    return {'evidence': evidence, 'coverage': coverage, 'unavailable': unavailable}
