"""Read-only WGM map browser with native terrain texture colors."""
from dataclasses import dataclass
from pathlib import Path
import struct
from functools import lru_cache
from PIL import Image, ImageTk
import tkinter as tk
from tkinter import ttk

class MapError(ValueError):
    pass

class Reader:
    def __init__(self, data): self.data, self.pos = data, 0
    def take(self, n):
        if n < 0 or self.pos+n > len(self.data): raise MapError('맵 데이터가 잘렸습니다.')
        v=self.data[self.pos:self.pos+n]; self.pos+=n; return v
    def unpack(self, fmt): return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

@dataclass
class MapData:
    layers: list
    starts: list
    markers: list
    description: str
    theme: int


def object_kinds(game_dir):
    """Use the same STB category column as the game's resource loader."""
    p=Path(game_dir)/'Data'
    idx=(p/'STBnANI.IDX').read_bytes()
    result=[]
    with (p/'STBnANI.FDB').open('rb') as archive:
        for name in (b'STB\\DATA_C_MAPOBJ.STB', b'STB\\DATA_G_MAPOBJ.STB'):
            i=idx.upper().find(name+b'\0')
            if i<4: raise MapError('맵 오브젝트 종류 자료를 찾을 수 없습니다.')
            offset=struct.unpack_from('<I',idx,i-4)[0]
            archive.seek(offset); size=struct.unpack('<I',archive.read(4))[0]
            if size>1000000: raise MapError('맵 오브젝트 자료 크기가 잘못되었습니다.')
            b=archive.read(size)
            if b[:4]!=b'STB1': raise MapError('지원하지 않는 오브젝트 자료입니다.')
            off,rows,cols=struct.unpack_from('<III',b,4)
            if rows>10000 or not 2<=cols<=64: raise MapError('잘못된 오브젝트 표입니다.')
            r=Reader(b);r.pos=off;kinds=[]
            for _ in range(rows-1):
                cells=[]
                for _ in range(cols-1):
                    n,=r.unpack('<H');cells.append(r.take(n).decode('cp949',errors='replace'))
                kinds.append(int(cells[1]))
            result.append(kinds)
    return result


def read_map(path, kinds):
    p=Path(path)
    if p.stat().st_size>8000000: raise MapError('지원하지 않는 맵 크기입니다.')
    r=Reader(p.read_bytes()); header=r.take(12)
    if header[0] not in (0,1,2) or header[1] not in (0,1) or header[2]>8: raise MapError('지원하지 않는 맵 형식입니다.')
    starts=[r.unpack('<BBhh') for _ in range(header[2])]
    n,=r.unpack('<I');description=r.take(n).rstrip(b'\0').decode('cp949',errors='replace')
    r.take(24+204)
    layers=[]
    for _ in range(header[1]+1):
        w,h=r.unpack('<HH')
        if not (4<=w<=200 and 4<=h<=200): raise MapError('지원하지 않는 지도 크기입니다.')
        tiles=[]
        for y in range(h):
            tiles.append(r.unpack('<'+'h'*((w+3)//4)))
        r.take(((w//4+1)//2+1)*((h+1)//2)*2)
        layers.append((w,h,tiles))
    for size in (58,58,76):
        count,=r.unpack('<H');r.take(count*size)
    units,objects=r.unpack('<HH');r.take(units*17)
    markers=[]
    for _ in range(objects):
        layer,category,shape,x,y=r.unpack('<BBHii')
        amount=r.unpack('<i')[0] if category==5 else None
        variant=r.take(1)[0]
        if category not in (4,5) or layer>=len(layers): continue
        bank=kinds[min(variant,1)]
        if shape>=len(bank): continue
        kind=bank[shape]
        label='gold' if kind==9 and (amount is None or amount>0) else 'entrance' if kind in (10,11) else None
        if label and 0<=x<layers[layer][0] and 0<=y<layers[layer][1]:
            markers.append((layer,label,x,y))
    return MapData(layers,starts,markers,description,header[0])


def _terrain_data(game_dir, theme, cave=False):
    name='CAVE' if cave else ('GRASSY','WILDERNESS','RUINS')[theme]
    root=Path(game_dir)/'Data';idx=(root/'GameDATA.IDX').read_bytes()
    i=idx.upper().find(('TILE\\'+name+'.TIL').encode()+b'\0')
    if i<4: raise MapError('지형 텍스처를 찾을 수 없습니다.')
    off=struct.unpack_from('<I',idx,i-4)[0]
    with (root/'GameDATA.FDB').open('rb') as archive:
        archive.seek(off);size=struct.unpack('<I',archive.read(4))[0]
        if size>64000000: raise MapError('지형 텍스처 크기가 잘못되었습니다.')
        b=archive.read(size)
    palettes,tiles,pixels=struct.unpack_from('<BHH',b,16)
    if tiles>10000 or pixels!=4096: raise MapError('지원하지 않는 지형 텍스처입니다.')
    return b,palettes,tiles


def terrain_textures(game_dir,theme,cave=False):
    return _terrain_textures(str(Path(game_dir).resolve()),0 if cave else theme,cave)


@lru_cache(maxsize=4)
def _terrain_textures(game_dir, theme, cave=False):
    """The 4096 samples form a 128x64 diamond, not a 64x64 square.

    Native 4276c4 reads row masks after three palette banks. Native 437270
    uses their source offset, destination X and run length for minimap tiles.
    """
    b,palettes,tiles=_terrain_data(game_dir,theme,cave)
    palette_offset=21
    mask_offset=21+palettes*1536
    mask=[struct.unpack_from('<HBB',b,mask_offset+y*4) for y in range(64)]
    if sum(length for _,_,length in mask)!=4096: raise MapError('지형 경계 마스크가 잘못되었습니다.')
    r=Reader(b);r.pos=struct.unpack_from('<I',b,4)[0]
    textures=[]
    for _ in range(tiles):
        flags=r.take(5);raw=r.take(4096*(2 if flags[0] else 1))
        colors=struct.unpack('<4096H',raw) if flags[0] else [struct.unpack_from('<H',b,palette_offset+flags[1]*512+n*2)[0] for n in raw]
        rgba=bytearray(128*64*4)
        for y,(source,x,length) in enumerate(mask):
            if source+length>4096 or x+length>128: raise MapError('잘못된 지형 마스크 범위입니다.')
            for dx in range(length):
                color=colors[source+dx];dst=(y*128+x+dx)*4
                rgba[dst:dst+4]=bytes((((color>>11)&31)*255//31,((color>>5)&63)*255//63,(color&31)*255//31,255))
        textures.append(Image.frombytes('RGBA',(128,64),bytes(rgba)).resize((32,16),Image.Resampling.LANCZOS))
    return tuple(textures)


def terrain_colors(game_dir,theme,cave=False):
    # Kept for callers needing a compact legend; previews use actual textures.
    colors=[]
    for texture in terrain_textures(str(game_dir),theme,cave):
        rgb=texture.convert('RGB').resize((1,1),Image.Resampling.BOX).getpixel((0,0))
        colors.append('#%02x%02x%02x'%rgb)
    return colors


def render_terrain(layer,textures):
    w,h,rows=layer
    image=Image.new('RGBA',(w*8,h*8),(23,28,32,255))
    for y,row in enumerate(rows):
        for col,tile in enumerate(row):
            if not 0<=tile<len(textures): raise MapError(f'지원하지 않는 지형 타일: {tile}')
            image.alpha_composite(textures[tile],(col*32+(16 if y%2 else 0),y*8))
    return image.convert('RGB')


class MapPreviewTab(ttk.Frame):
    def __init__(self, notebook, directory):
        super().__init__(notebook); notebook.add(self,text='맵 프리뷰')
        self.directory=directory;self.maps=[];self.current=None;self.kinds=None;self.colors=[];self.terrains=[];self.preview_image=None
        top=ttk.Frame(self);top.pack(fill='x',padx=8,pady=6)
        self.search=tk.StringVar();ttk.Entry(top,textvariable=self.search).pack(side='left',fill='x',expand=True)
        ttk.Button(top,text='새로고침',command=self.refresh).pack(side='right',padx=4)
        self.search.trace_add('write',lambda *_:self.filter())
        self.list=ttk.Treeview(self,columns=('folder',),show='tree headings',height=5,selectmode='browse')
        self.list.heading('#0',text='맵 이름');self.list.heading('folder',text='분류')
        self.list.column('#0',width=260);self.list.column('folder',width=120)
        self.list.pack(fill='x',padx=8)
        scrollbar=ttk.Scrollbar(self,orient='vertical',command=self.list.yview)
        self.list.configure(yscrollcommand=scrollbar.set)
        scrollbar.place(in_=self.list,relx=1,rely=0,relheight=1,anchor='ne')
        self.list.bind('<<TreeviewSelect>>',self.select)
        controls=ttk.Frame(self);controls.pack(fill='x',padx=8,pady=5)
        self.layer=tk.StringVar(value='지상');self.layers=ttk.Combobox(controls,textvariable=self.layer,values=('지상','지하'),state='readonly',width=6)
        self.layers.pack(side='left');self.layers.bind('<<ComboboxSelected>>',lambda _:self.draw())
        self.options={}
        for key,label in [('start','스타팅'),('gold','금광 (노랑)'),('entrance','입구 (파랑)')]:
            v=tk.BooleanVar(value=True);self.options[key]=v
            ttk.Checkbutton(controls,text=label,variable=v,command=self.draw).pack(side='left',padx=4)
        self.canvas=tk.Canvas(self,background='#171c20',highlightthickness=0)
        self.canvas.pack(fill='both',expand=True,padx=8)
        self.canvas.bind('<Configure>',lambda _:self.draw())
        self.status=tk.StringVar(value='새로고침을 눌러 설치된 맵을 확인하세요.')
        ttk.Label(self,textvariable=self.status,wraplength=450).pack(fill='x',padx=8,pady=5)
        self.after(100,self.refresh)

    def refresh(self):
        root=Path(self.directory())
        self.current=None;self.kinds=None
        try:
            self.maps=sorted((root/'Maps').rglob('*.wgm'),key=lambda p:str(p).casefold())
            self.kinds=object_kinds(root)
            self.status.set(f'{len(self.maps)}개 맵 · 지형·스타팅·금광·입구 프리뷰')
        except (OSError,ValueError,struct.error) as e:
            self.status.set(f'맵 자료 확인 실패: {e}');self.maps=[]
        self.filter();self.draw()

    def filter(self):
        self.list.delete(*self.list.get_children())
        q=self.search.get().casefold()
        for i,p in enumerate(self.maps):
            if q in p.stem.casefold(): self.list.insert('', 'end',iid=str(i),text=p.stem,values=(p.parent.name,))

    def select(self,_=None):
        selection=self.list.selection()
        if not selection:return
        try:
            p=self.maps[int(selection[0])];self.current=read_map(p,self.kinds)
            self.terrains=[render_terrain(layer,terrain_textures(str(self.directory()),self.current.theme,i==1)) for i,layer in enumerate(self.current.layers)]
            self.layers.configure(values=('지상','지하','모두') if len(self.current.layers)==2 else ('지상',))
            self.layer.set('지상')
            w,h,_=self.current.layers[0]
            gold=sum(m[1]=='gold' for m in self.current.markers);entrances=sum(m[1]=='entrance' for m in self.current.markers)
            self.status.set(f'{p.stem} · {w}×{h} · 스타팅 {len(self.current.starts)} · 금광 {gold} · 입구 {entrances}\n지형: 원본 타일 텍스처·마름모 경계 · 지상/지하 분리')
        except (OSError,ValueError,struct.error) as e:
            self.current=None;self.status.set(f'이 맵을 읽을 수 없습니다: {e}')
        self.draw()

    def draw(self):
        c=self.canvas;c.delete('all')
        if not self.current:return
        selected=list(range(len(self.current.layers))) if self.layer.get()=='모두' else [0 if self.layer.get()=='지상' else 1]
        available_w=max(1,c.winfo_width()-20);available_h=max(1,c.winfo_height()-36)
        pane_w=available_w/len(selected)
        self.preview_images=[]
        for pane,layer in enumerate(selected):
            w,h,_=self.current.layers[layer]
            scale=min((pane_w-10)/w,available_h/h)
            scale=max(scale,0.001)
            ox=10+pane*pane_w+(pane_w-w*scale)/2;oy=28+(available_h-h*scale)/2
            c.create_text(10+pane*pane_w+pane_w/2,12,text='지상' if layer==0 else '지하',fill='#ffffff')
            resized=self.terrains[layer].resize((max(1,round(w*scale)),max(1,round(h*scale))),Image.Resampling.LANCZOS)
            photo=ImageTk.PhotoImage(resized);self.preview_images.append(photo)
            c.create_image(ox,oy,image=photo,anchor='nw')
            for l,kind,x,y in self.current.markers:
                if l!=layer or not self.options[kind].get():continue
                px=ox+x*scale;py=oy+y*scale;size=4
                c.create_rectangle(px-size,py-size,px+size,py+size,fill='#ffdf32' if kind=='gold' else '#358cff',outline='#111111')
            if layer==0 and self.options['start'].get():
                colors=('#ff6262','#68a9ff','#68ee88','#ed7bff','#ffb65c','#70e7e7','#fafafa','#d4bb80')
                for slot,_,x,y in self.current.starts:
                    px=ox+x*scale;py=oy+y*scale
                    c.create_oval(px-9,py-9,px+9,py+9,fill=colors[slot%8],outline='#111111')
                    c.create_text(px,py,text=str(slot+1),fill='black',font=('Arial',9,'bold'))
