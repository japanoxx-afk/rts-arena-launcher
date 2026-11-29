"""Edit only cnc-ddraw's global section; preserve other game profiles."""
import re
from pathlib import Path
from math import gcd

SECTION = re.compile(r"^\s*\[([^]\r\n]+)\].*$", re.MULTILINE)

def bounds(text):
    sections = list(SECTION.finditer(text))
    for index, match in enumerate(sections):
        if match.group(1).strip().lower() == "ddraw":
            return match.end(), sections[index+1].start() if index+1 < len(sections) else len(text)
    raise ValueError("ddraw.ini에 [ddraw] 섹션이 없습니다.")

def read_global(text):
    start, end = bounds(text)
    result = {}
    for line in text[start:end].splitlines():
        line = line.strip()
        if not line or line.startswith((";", "#")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip().lower()] = value.strip()
    return result

def update_global(text, values):
    start, end = bounds(text)
    section = text[start:end]
    newline = "\r\n" if "\r\n" in text else "\n"
    for key, value in values.items():
        pattern = re.compile(r"^(\s*)" + re.escape(key) + r"\s*=[^\r\n]*", re.MULTILINE)
        if pattern.search(section):
            section = pattern.sub(lambda m: m.group(1) + key + "=" + str(value), section)
        else:
            if not section.endswith(("\n", "\r")):
                section += newline
            section += key + "=" + str(value) + newline
    return text[:start] + section + text[end:]


def migrate_display(config):
    """Replace v18's letterboxed default once; retain subsequent user choices."""
    settings=config.setdefault('display',{})
    if settings.get('profile')!='fill-v19':
        settings.update(profile='fill-v19',integer_scaling=False,maintas=True,
                        renderer='auto',shader='Bicubic')
    return settings


def apply_runtime_display(folder, mode, config):
    """Apply persisted output settings to the actual isolated execution folder."""
    width,height=map(int,mode.split('x'))
    settings=migrate_display(config)
    path=Path(folder)/'ddraw.ini'
    original=path.read_bytes()
    text=original.decode('utf-8')
    current=read_global(text)
    sharp=settings.get('integer_scaling',False)
    aspect=sharp or settings.get('maintas',True)
    divisor=gcd(width,height)
    values={'boxing':str(sharp).lower(),'maintas':str(aspect).lower(),
            'aspect_ratio':f'{width//divisor}:{height//divisor}' if aspect else '',
            'adjmouse':'true','savesettings':0}
    if sharp:
        values.update(d3d9_filter=0,shader='Nearest neighbor')
    else:
        values.update(d3d9_filter=2,shader=settings.get('shader',''))
    if settings:
        windowed=settings.get('windowed',True)
        values.update(windowed=str(windowed).lower(),fullscreen=str(not windowed).lower(),
                      width=settings.get('width',width),height=settings.get('height',height),
                      renderer=settings.get('renderer',current.get('renderer','gdi')))
    output=update_global(text,values)
    if output!=text:
        backup=path.with_name('ddraw.ini.before-display-v18')
        if not backup.exists():backup.write_bytes(original)
        path.write_bytes(output.encode('utf-8'))
