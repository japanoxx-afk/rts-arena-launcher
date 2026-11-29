"""Build a separate four-direction terrain experiment; never overwrite originals."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import pefile
from PIL import Image
from tools.editor_terrain_codec import (read_brg,write_brg,decode_sprite,append_sprite,tile_records,append_tiles,append_thumbnails)

ROOT=Path(__file__).resolve().parents[1]
SOURCE=Path(r'C:\Users\seo\Downloads\DGGL\Games\WangGun_Win_221105')
EDITOR_HASH='0ec003f7d393e3962691074dfe5c6f519212aab415efb7bb2127d03b52ddc649'


def read_asset(folder,bank,name):
    idx=(folder/'Data'/(bank+'.IDX')).read_bytes()
    matches=list(re.finditer(re.escape(name.encode()+b'\0'),idx,re.I))
    if not matches:raise ValueError('Missing asset '+name)
    offsets={struct.unpack_from('<I',idx,m.start()-4)[0] for m in matches}
    if len(offsets)!=1:raise ValueError('Ambiguous asset '+name)
    with (folder/'Data'/(bank+'.FDB')).open('rb') as f:
        f.seek(offsets.pop());size=struct.unpack('<I',f.read(4))[0];data=f.read(size)
    if len(data)!=size:raise ValueError('Truncated asset')
    return data


def replace_assets(folder,bank,assets):
    index=folder/'Data'/(bank+'.IDX');archive=folder/'Data'/(bank+'.FDB')
    idx=bytearray(index.read_bytes())
    # Detach before appending, because the trial's pristine assets use hard links.
    temp=archive.with_suffix('.FDB.new');shutil.copyfile(archive,temp)
    with temp.open('ab') as f:
        for name,data in assets.items():
            matches=list(re.finditer(re.escape(name.encode()+b'\0'),idx,re.I))
            if not matches:raise ValueError('Missing archive entry '+name)
            off=f.tell();f.write(struct.pack('<I',len(data)));f.write(data)
            for m in matches:struct.pack_into('<I',idx,m.start()-4,off)
    temp.replace(archive)
    temp=index.with_suffix('.IDX.new');temp.write_bytes(idx);temp.replace(index)


def patch_editor(data,labels,thumbnail_bases=(40,42,40),asset_root=None):
    if hashlib.sha256(data).hexdigest()!=EDITOR_HASH:raise ValueError('Unsupported editor')
    pe=pefile.PE(data=data);out=bytearray(data)
    align=lambda n,a:(n+a-1)//a*a
    last=pe.sections[-1]
    rva=align(last.VirtualAddress+last.Misc_VirtualSize,pe.OPTIONAL_HEADER.SectionAlignment)
    raw=align(len(out),pe.OPTIONAL_HEADER.FileAlignment)
    table=bytearray(3*1024)
    for theme,names in enumerate(labels):
        for i,name in enumerate(names):
            text=name.encode('cp949')
            if len(text)>31:raise ValueError('Label too long')
            at=theme*1024+i*32;table[at:at+len(text)]=text
    old_counts=(16,18,16)
    old_va=0x400000+rva+len(table);table+=struct.pack('<3I',*old_counts)
    thumbs_va=0x400000+rva+len(table);table+=struct.pack('<3I',*thumbnail_bases)
    hook_va=0x400000+rva+len(table)
    code=bytearray.fromhex('9c50528b90b00000008b0d0cc850000fb60548c75000')
    code+=b'\x3b\x14\x85'+struct.pack('<I',old_va)
    branch=len(code);code+=b'\x72\x00'
    code+=b'\x8b\x0c\x85'+struct.pack('<I',thumbs_va)
    code+=b'\x2b\x0c\x85'+struct.pack('<I',old_va)
    code[branch+1]=len(code)-(branch+2)
    code+=bytes.fromhex('5a589dc3');table+=code
    if asset_root is not None:
        # Keep archive access stable after Open/Save dialogs change the cwd.
        for bank in ['GameDATA','STBnANI','MapEditor','Patch01','Patch02']:
            for extension in ['IDX','FDB']:
                name=f'Data\\{bank}.{extension}'.encode('ascii')
                matches=list(re.finditer(re.escape(name+b'\0'),data,re.I))
                if len(matches)!=1:raise ValueError('Ambiguous archive filename')
                old_va=0x400000+pe.get_rva_from_offset(matches[0].start())
                new_va=0x400000+rva+len(table)
                full=str(Path(asset_root)/'Data'/f'{bank}.{extension}').encode('cp949')+b'\0'
                if len(full)>255:raise ValueError('Trial asset path exceeds editor buffer')
                table+=full
                instruction=b'\x68'+struct.pack('<I',old_va)
                hits=list(re.finditer(re.escape(instruction),data))
                if not hits:raise ValueError('Missing archive constructor')
                for hit in hits:struct.pack_into('<I',out,hit.start()+1,new_va)
    hdr=last.get_file_offset()+40
    if hdr+40>pe.OPTIONAL_HEADER.SizeOfHeaders:raise ValueError('No section header room')
    size=align(len(table),pe.OPTIONAL_HEADER.FileAlignment)
    out.extend(b'\0'*(raw-len(out)));out.extend(table);out.extend(b'\0'*(size-len(table)))
    struct.pack_into('<8sIIIIIIHHI',out,hdr,b'.wgdir\0\0',len(table),rva,size,raw,0,0,0,0,0x60000020)
    struct.pack_into('<H',out,pe.FILE_HEADER.get_field_absolute_offset('NumberOfSections'),len(pe.sections)+1)
    struct.pack_into('<I',out,pe.OPTIONAL_HEADER.get_field_absolute_offset('SizeOfImage'),align(rva+len(table),pe.OPTIONAL_HEADER.SectionAlignment))
    # Only ground-theme label lookups change. Underground keeps its native table.
    for va,old,new in [(0x430158,b'\xc1\xe2\x08',b'\xc1\xe2\x0a'),
                       (0x4309d9,b'\xc1\xe1\x08',b'\xc1\xe1\x0a')]:
        off=pe.get_offset_from_rva(va-0x400000)
        if out[off:off+len(old)]!=old:raise ValueError('Unexpected label lookup')
        out[off:off+len(old)]=new
    for va in [0x430161,0x4309e2]:
        off=pe.get_offset_from_rva(va-0x400000)
        # LEA has a three-byte opcode+SIB followed by its displacement.
        old=struct.pack('<I',0x4fd1b8);at=out.find(old,off,off+10)
        if at<0:raise ValueError('Unexpected label address')
        struct.pack_into('<I',out,at,0x400000+rva)
    off=pe.get_offset_from_rva(0x431861-0x400000)
    if out[off:off+6]!=bytes.fromhex('8b0d0cc85000'):raise ValueError('Unexpected thumbnail lookup')
    out[off:off+6]=b'\xe8'+struct.pack('<i',hook_va-0x431866)+b'\x90'
    off=pe.get_offset_from_rva(0x43210f-0x400000)
    if out[off:off+6]!=bytes.fromhex('ff1524d44a00'):raise ValueError('Unexpected registry directory switch')
    # The trial must keep its launch working directory, never load the installed
    # game's assets through its registry InstallPath.
    out[off:off+6]=bytes.fromhex('83c40431c040')
    return bytes(out)


def build(destination=None, art_root=None):
    destination=Path(destination or ROOT/'research/editor-directions/trial')
    art_root=Path(art_root or ROOT/'research/editor-directions/approved-v5')
    if destination.exists():raise ValueError('Trial folder already exists; use a fresh destination')
    if hashlib.sha256((SOURCE/'MapEditor.exe').read_bytes()).hexdigest()!=EDITOR_HASH:raise ValueError('Unsupported editor')
    def copy(src,dst):
        if Path(src).suffix.lower() in ('.fdb','.idx'):
            os.link(src,dst);return dst
        return shutil.copy2(src,dst)
    shutil.copytree(SOURCE,destination,copy_function=copy,ignore=shutil.ignore_patterns('.wanggun-launcher','DOOGIE','DosBox','*.ERR'))
    game_assets={};editor_assets={};all_labels=[];manifest=[];thumbnail_bases=[]
    for theme in ['GRASSY','WILDERNESS','RUINS']:
        brg=read_asset(SOURCE,'GameDATA','TILE\\'+theme+'.BRG')
        til=read_asset(SOURCE,'GameDATA','TILE\\'+theme+'.TIL')
        spr=read_asset(SOURCE,'MapEditor','IMAGE\\'+theme+'BRIDGE.SPR')
        base,n,decor,templates=read_brg(brg);frames,_,_=decode_sprite(spr)
        _,count,banks=tile_records(til)
        if len(frames)!=len(templates):raise ValueError('Sprite/template mismatch')
        names=['왼쪽 다리','오른쪽 다리']
        if n==8:names+=['왼쪽 늪지 언덕','오른쪽 늪지 언덕']
        names+=['왼쪽 절벽 언덕','오른쪽 절벽 언덕','왼쪽 성벽 계단','오른쪽 성벽 계단']
        if len(names)!=n:raise ValueError('Unknown terrain set')
        names += [f'지형 장식 {i+1}' for i in range(decor)]
        additions=[];new_frames=[];new_tiles=[];new_flags=[]
        for i in range(n):
            source=templates[i];centers=source.tile_centers();mapping={}
            # Graphics and connectivity use the same north-facing ground plan.
            # Re-rendered hill assets repair the upside-down painted rock faces
            # while keeping the soil exit on the outer NE/NW half.
            is_hill = 2 <= i < n-2
            rotated=frames[i].transpose(Image.Transpose.ROTATE_180)
            override=art_root/f'{theme}-{i}.png'
            if is_hill and not override.is_file():
                raise ValueError(f'Missing reviewed north-facing hill: {override}')
            if override.is_file():
                rotated=Image.open(override).convert('RGBA')
                if rotated.size!=frames[i].size:raise ValueError('Wrong approved sprite dimensions')
            for tile,(x,y) in sorted(centers.items()):
                mapping[tile]=count+len(new_tiles)-base
                # Original sprites exclude one pixel on each horizontal edge.
                # Add it back before cutting the native 128x64 diamond samples.
                canvas=Image.new('RGBA',(source.width*32,source.height*32));canvas.paste(rotated,(1,0))
                rx=source.width*32-x;ry=source.height*32-y
                crop=canvas.crop((rx-64,ry-32,rx+64,ry+32)).convert('RGB')
                new_tiles.append(crop);new_flags.append(banks[1][base+tile][:5])
            additions.append(source.rotated(mapping));new_frames.append(rotated)
            direction='2시' if i%2==0 else '10시'
            label=names[i].replace('왼쪽',direction).replace('오른쪽',direction)
            names.append(label)
            manifest.append({'theme':theme,'source':i,'new':len(templates)+len(additions)-1,'direction':direction,'label':label,'art':'approved' if override.is_file() else 'north-facing-v5' if is_hill else 'rotation-draft'})
        # Appending after ALL old templates preserves every existing template ID.
        # Decorations remain available, temporarily in the same terrain list.
        game_assets['TILE\\'+theme+'.BRG']=write_brg(base,len(templates)+n,0,templates+additions)
        game_assets['TILE\\'+theme+'.TIL']=append_tiles(til,new_tiles,new_flags)
        editor_assets['IMAGE\\'+theme+'BRIDGE.SPR']=append_sprite(spr,new_frames)
        thumb=read_asset(SOURCE,'MapEditor','IMAGE\\'+theme+'SELECT.IMG')
        thumb,thumb_base=append_thumbnails(thumb,new_frames)
        editor_assets['IMAGE\\'+theme+'SELECT.IMG']=thumb
        thumbnail_bases.append(thumb_base)
        all_labels.append(names)
    replace_assets(destination,'GameDATA',game_assets)
    replace_assets(destination,'MapEditor',editor_assets)
    replace_assets(destination,'Patch01',{'TILE\\WILDERNESS.TIL':game_assets['TILE\\WILDERNESS.TIL']})
    editor=destination/'MapEditor.exe';editor.write_bytes(patch_editor(editor.read_bytes(),all_labels,thumbnail_bases,destination))
    (destination/'terrain-experiment.json').write_text(json.dumps({'experimental':True,'original_editor_sha256':EDITOR_HASH,'entries':manifest,'limitations':['Rotated drafts require visual QA and replacement with approved re-rendered art.','Native placement, save/load and game traversal validation pending.','Not compatible with unmodified game asset sets.']},ensure_ascii=False,indent=2),encoding='utf-8')
    return destination

if __name__=='__main__':print(build())
