"""Small semantic writer for equivalent Markdown and offline HTML reports."""
import base64
import html
import json
import mimetypes
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote
from report_design import stylesheet


VISUAL_REFERENCE = re.compile(r'\{\{(figure|table):(?:([A-Za-z0-9_-]+)\}\})?')


def md(value):
    text = re.sub(r'([\\`*_\[\]<>|#~])', r'\\\1', str(value).replace('&', '&amp;')).replace('\r', '')
    text = re.sub(r'(?m)^([ \t]*)([-+]|[0-9]+[.)])(?=\s|$)',
                  lambda m: m[1]+m[2][:-1]+'\\'+m[2][-1], text)
    text = re.sub(r'(?m)^([ \t]*)([=-]{2,})\s*$',
                  lambda m: m[1]+''.join('\\'+c for c in m[2]), text)
    return re.sub(r'(?m)^( {4,}|\t+)', lambda m: '&#32;'*len(m[0]), text)


def anchor(kind, identity):
    return kind+'-'+str(identity).encode('utf-8').hex()


def reader_attribute(kind, identity):
    if kind not in {'item', 'claim', 'figure', 'table', 'table-note', 'reading', 'section',
                    'section-field', 'evidence', 'claim-value'}:
        raise ValueError('Unknown reader coverage marker')
    return ' data-reader-'+kind+'="'+html.escape(str(identity), quote=True)+'"'


def table_caption(table, label):
    caption = f"{label['table']} {table['number']}. {table['title']}"
    return caption + (f" ({label['continued']})" if table['continued'] else '')


def image_data(path):
    path = Path(path)
    payload = path.read_bytes()
    if path.suffix.lower() == '.svg':
        root = ET.fromstring(payload)
        for node in root.iter():
            if node.tag.split('}')[-1].lower() in {'script', 'foreignobject'}:
                raise ValueError('Active SVG content is not supported in reports')
            for key, value in node.attrib.items():
                key = key.split('}')[-1].lower()
                if key.startswith('on') or (key in {'href', 'src'} and not value.startswith('#')):
                    raise ValueError('External or active SVG resources are not supported')
        text = payload.decode('utf-8-sig')
        if re.search(r'@import|url\(\s*[\"\']?(?!#)', text, re.I):
            # Matplotlib commonly uses url(#clip-id), which is a local reference.
            for target in re.findall(r'url\(([^)]*)\)', text, re.I):
                if not target.strip(' \"\'').startswith('#'):
                    raise ValueError('SVG must be self-contained')
            if '@import' in text.lower():
                raise ValueError('SVG imports are not supported')
    mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
    return 'data:'+mime+';base64,'+base64.b64encode(payload).decode('ascii')


class Writer:
    def __init__(self, output, output_format, title, language, theme, visual_references=None):
        self.output = Path(output)
        self.html = output_format == 'html'
        self.visual_references = visual_references
        self.title = self.display_text(title)
        self.language = {'Chinese': 'zh-CN', '中文': 'zh-CN', 'English': 'en'}.get(language, language)
        self.theme = theme
        self.parts = []
        self.sources = []

    def display_text(self, value):
        """Resolve reserved visual references before escaping reader prose."""
        text = str(value)
        if self.visual_references is None or '{{' not in text:
            return text

        def replace(match):
            kind, identity = match.groups()
            if identity is None:
                raise ValueError('Malformed '+kind+' reference in reader text: '+match.string[match.start():match.start()+80])
            key = kind+':'+identity
            if key not in self.visual_references:
                raise ValueError('Unknown visual reference in reader text: '+key)
            return self.visual_references[key]

        return VISUAL_REFERENCE.sub(replace, text)

    def relative(self, path):
        try:
            relative = os.path.relpath(Path(path).resolve(), self.output.parent.resolve()).replace('\\', '/')
        except ValueError:
            return Path(path).resolve().as_uri()
        return quote(relative, safe='/.-_~')

    def heading(self, level, text, identity=None):
        text = self.display_text(text)
        if self.html:
            attr = ' id="'+html.escape(identity, quote=True)+'"' if identity else ''
            self.parts.append(f'<h{level}{attr}>'+html.escape(text)+f'</h{level}>')
        else:
            if identity:
                self.parts.append('<a id="'+identity+'"></a>\n')
            self.parts.append('#'*level+' '+md(text)+'\n')

    def paragraph(self, text, css=None, *, reader=None):
        for part in re.split(r'\n\s*\n', self.display_text(text).strip()):
            if self.html:
                attr = ' class="'+css+'"' if css else ''
                if reader:
                    attr += reader_attribute(*reader)
                self.parts.append('<p'+attr+'>'+html.escape(part).replace('\n', '<br>')+'</p>')
            else:
                self.parts.append(md(part)+'\n')

    def field(self, label, text, css=None):
        text = self.display_text(text)
        if self.html:
            self.parts.append('<p'+(' class="'+css+'"' if css else '')+'><strong>'+html.escape(label)+': </strong>'+html.escape(str(text)).replace('\n', '<br>')+'</p>')
        else:
            self.parts.append('**'+md(label)+':** '+md(text)+'\n')

    def references(self, label, pairs, *, print_plain=False):
        if self.html:
            css = ' class="screen-companion-link"' if print_plain else ''
            links = []
            for text, url in pairs:
                escaped = html.escape(text)
                link = '<a'+css+' href="'+html.escape(url, quote=True)+'">'+escaped+'</a>'
                if print_plain:
                    link += '<span class="print-companion-label">'+escaped+'</span>'
                links.append(link)
            self.parts.append('<p class="meta">'+html.escape(label)+': '+' · '.join(links)+'</p>')
        else:
            self.parts.append(md(label)+': '+' · '.join('['+md(text)+']('+url+')' for text, url in pairs)+'\n')

    def container(self, tag, css, begin=True, *, reader=None):
        if self.html:
            attr = reader_attribute(*reader) if reader else ''
            self.parts.append('<'+tag+' class="'+css+'"'+attr+'>' if begin else '</'+tag+'>')

    def code(self, text):
        if self.html:
            self.parts.append('<pre><code>'+html.escape(text)+'</code></pre>')
        else:
            fence = '`'*(max([len(s) for s in re.findall(r'`+', text)]+[2])+1)
            self.parts.append(fence+'text\n'+text+'\n'+fence+'\n')

    def figure(self, path, caption, number, label, *, identity=None):
        title = label+' '+str(number)+'. '+self.display_text(caption)
        if self.html:
            attr = reader_attribute('figure', identity) if identity is not None else ''
            self.parts.append('<figure'+attr+'><img src="'+image_data(path)+'" alt="'+html.escape(title, quote=True)+'"><figcaption>'+html.escape(title)+'</figcaption></figure>')
        else:
            self.parts.append('!['+md(title)+']('+self.relative(path)+')\n\n'+md(title)+'\n')

    def table(self, headers, rows, caption=None, *, identity=None, claim_links=True):
        headers = [' '.join(self.display_text(h).split()) for h in headers]
        def cell(c):
            if isinstance(c, dict):
                return {**c, 'text': self.display_text(c['text'])}
            return {'text': self.display_text(c), 'number': False}
        rows = [[cell(c) for c in r] for r in rows]
        numeric = [bool(rows) and all(r[i].get('number') for r in rows) for i in range(len(headers))]
        if self.html:
            attr = reader_attribute('table', identity) if identity is not None else ''
            table_class = 'table-wrap small-table' if len(rows) <= 8 else 'table-wrap'
            self.parts.append('<div class="'+table_class+'"><table'+attr+'>')
            if caption:
                self.parts.append('<caption>'+html.escape(self.display_text(caption))+'</caption>')
            self.parts.append('<thead><tr>'+''.join('<th scope="col"'+(' class="number"' if numeric[i] else '')+'>'+html.escape(h)+'</th>' for i, h in enumerate(headers))+'</tr></thead><tbody>')
            for row in rows:
                self.parts.append('<tr>')
                for c in row:
                    ref = (' <a class="claim-ref" href="#'+anchor('claim', c['claim_id'])+'">['+html.escape(c['claim_id'])+']</a>') if claim_links and c.get('claim_id') else ''
                    value = html.escape(c['text']).replace('\n', '<br>')
                    if identity is not None and c.get('claim_id'):
                        value = '<span data-reader-cell="'+html.escape(c['claim_id'], quote=True)+'">'+value+'</span>'
                    self.parts.append('<td'+(' class="number"' if c.get('number') else '')+(' title="'+html.escape(c['raw'], quote=True)+'"' if 'raw' in c else '')+'>'+value+ref+'</td>')
                self.parts.append('</tr>')
            self.parts.append('</tbody></table></div>')
        else:
            if caption:
                self.paragraph(caption)
            self.parts += ['| '+' | '.join(md(h) for h in headers)+' |', '| '+' | '.join('---:' if n else '---' for n in numeric)+' |']
            for row in rows:
                self.parts.append('| '+' | '.join(md(c['text']).replace('\n', '<br>')+(' ['+md(c['claim_id'])+'](#'+anchor('claim', c['claim_id'])+')' if claim_links and c.get('claim_id') else '') for c in row)+' |')
            self.parts.append('')

    def presentation_table(self, table, label, readings, tracked, *, claim_links=True, track_note=False):
        identity = table['logical_id']
        headers = [column['label']+(' ('+column['unit']+')' if column.get('unit') else '') for column in table['columns']]
        self.table(headers, table['rows'], table_caption(table, label), identity=identity if tracked else None,
                   claim_links=claim_links)
        self.paragraph(table['note'], 'meta', reader=('table-note', table['id']) if track_note else None)
        if tracked and table['last_part']:
            key = 'table:'+identity
            self.paragraph(readings[key], 'visual-reading', reader=('reading', key))

    def finish(self):
        content = '\n'.join(self.parts)+'\n'
        if not self.html:
            return content
        csp = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
        return ('<!doctype html>\n<html lang="'+html.escape(self.language, quote=True)+'"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="generator" content="wireless-whitepaper-v1">'
                '<meta name="wireless-source-manifest" content="'+html.escape(json.dumps(self.sources, ensure_ascii=False), quote=True)+'">'
                '<meta http-equiv="Content-Security-Policy" content="'+html.escape(csp, quote=True)+'">'
                '<title>'+html.escape(self.title)+'</title><style>'+stylesheet(self.theme)+'</style></head><body><main>'+content+'</main></body></html>\n')
