"""Lossless readers for the original terrain banks; experimental reverse exits.

All builders return new bytes. Installed assets are never modified in place.
"""
from dataclasses import dataclass
import struct
from PIL import Image

@dataclass
class BridgeTemplate:
    width: int
    height: int
    cells: bytes

    def rotated(self, tiles):
        cells=[]
        for i in reversed(range(self.width*self.height)):
            cell=bytearray(self.cells[i*8:i*8+8])
            cell[1]=((cell[1]&3)<<2)|((cell[1]&12)>>2)|(cell[1]&240)
            tile=struct.unpack_from('<H',cell,6)[0]
            if tile:struct.pack_into('<H',cell,6,tiles[tile])
            cells.append(cell)
        return BridgeTemplate(self.width,self.height,b''.join(cells))

    def tile_centers(self):
        coords={}
        for y in range(self.height):
            for x in range(self.width):
                tile=struct.unpack_from('<H',self.cells,(y*self.width+x)*8+6)[0]
                if tile:coords.setdefault(tile,[]).append((x*32+16,y*32+16))
        return {k:(sum(x for x,y in v)//len(v),sum(y for x,y in v)//len(v)) for k,v in coords.items()}


def read_brg(data):
    base,terrain,decor=struct.unpack_from('<HII',data);p=10;templates=[]
    if terrain+decor>30:raise ValueError('Too many bridge templates')
    for _ in range(terrain+decor):
        w,h=struct.unpack_from('<II',data,p);p+=8
        if not 0<w<=64 or not 0<h<=64:raise ValueError('Invalid bridge size')
        n=w*h*8;cells=data[p:p+n];p+=n
        if len(cells)!=n:raise ValueError('Truncated bridge')
        templates.append(BridgeTemplate(w,h,cells))
    if p!=len(data):raise ValueError('Unexpected bridge trailer')
    return base,terrain,decor,templates


def write_brg(base,terrain,decor,templates):
    if terrain+decor!=len(templates):raise ValueError('Invalid template count')
    return struct.pack('<HII',base,terrain,decor)+b''.join(struct.pack('<II',t.width,t.height)+t.cells for t in templates)


from functools import lru_cache

@lru_cache(maxsize=65536)
def _nearest(color,palette):
    r=(color>>11)&31;g=(color>>5)&63;b=color&31
    return min(range(256),key=lambda i: ((palette[i]>>11)-r)**2*4+(((palette[i]>>5)&63)-g)**2+((palette[i]&31)-b)**2*4)

def nearest_index(rgb,palette):
    return _nearest(packed_color(rgb,1),palette)


def packed_color(rgb,bank):
    r,g,b=rgb[:3];r>>=3;b>>=3
    if bank==1:return r<<11|(g>>2)<<5|b
    if bank==2:return r<<10|(g>>3)<<5|b
    if bank==3:return b<<11|(g>>2)<<5|r
    raise ValueError('Unsupported color bank')


def decode_sprite(data,bank=1):
    groups=struct.unpack_from('<H',data,16)[0]
    counts=struct.unpack_from('<'+'H'*groups,data,18)
    p=struct.unpack_from('<I',data,bank*4)[0];frames=[];records=[]
    for _ in range(sum(counts)):
        start=p
        flags,*rect,w,h=struct.unpack_from('<HhhhhHH',data,p);p+=14
        offsets=struct.unpack_from('<'+'I'*h,data,p);p+=4*h
        size=struct.unpack_from('<I',data,p)[0];p+=4
        raw=data[p:p+size];p+=size
        image=Image.new('RGBA',(w,h));pixels=image.load()
        for y,offset in enumerate(offsets):
            q=offset*2;x=0
            while True:
                skip,run=struct.unpack_from('<HH',raw,q);q+=4
                if not run:break
                x+=skip
                for _ in range(run):
                    c=struct.unpack_from('<H',raw,q)[0];q+=2
                    if not 0<=x<w:raise ValueError('Invalid sprite span')
                    if bank==1:rgb=((c>>11)*255//31,((c>>5)&63)*255//63,(c&31)*255//31)
                    elif bank==2:rgb=((c>>10)*255//31,((c>>5)&31)*255//31,(c&31)*255//31)
                    else:rgb=((c&31)*255//31,((c>>5)&63)*255//63,(c>>11)*255//31)
                    pixels[x,y]=(*rgb,255);x+=1
        frames.append(image);records.append(data[start:p])
    return frames,records,p


def encode_sprite(image,bank,palette=None):
    w,h=image.size;pixels=image.load();raw=bytearray();offsets=[]
    for y in range(h):
        offsets.append(len(raw)//2);x=0;previous=0
        while x<w:
            while x<w and pixels[x,y][3]<128:x+=1
            if x==w:break
            start=x
            while x<w and pixels[x,y][3]>=128:x+=1
            raw+=struct.pack('<HH',start-previous,x-start)
            raw+=(struct.pack('<'+'H'*(x-start),*(packed_color(pixels[q,y],bank) for q in range(start,x))) if bank else bytes(nearest_index(pixels[q,y],palette) for q in range(start,x)))
            if len(raw)%2:raw+=b'\0'
            previous=x
        raw+=b'\0\0\0\0'
    return struct.pack('<HhhhhHH',0,1,1,0,0,w,h)+struct.pack('<'+'I'*h,*offsets)+struct.pack('<I',len(raw))+raw


def append_sprite(data,images):
    """Append new one-frame groups without changing existing sprite IDs."""
    n=struct.unpack_from('<H',data,16)[0];prefix=bytearray(data[16:struct.unpack_from('<I',data,0)[0]])
    struct.pack_into('<H',prefix,0,n+len(images))
    prefix[2+n*2:2+n*2]=b'\1\0'*len(images)
    offsets=[struct.unpack_from('<I',data,k*4)[0] for k in range(4)]+[len(data)]
    palette_count=struct.unpack_from('<H',data,18+n*2)[0]
    palette=struct.unpack_from('<256H',data,20+n*2)
    banks=[]
    for bank in range(4):
        old=data[offsets[bank]:offsets[bank+1]]
        banks.append(old+b''.join(encode_sprite(im,bank,palette) for im in images))
    at=16+len(prefix);new_offsets=[]
    for bank in banks:new_offsets.append(at);at+=len(bank)
    return struct.pack('<4I',*new_offsets)+prefix+b''.join(banks)


def tile_records(data):
    palettes,count,samples=struct.unpack_from('<BHH',data,16)
    if samples!=4096:raise ValueError('Unsupported terrain mask')
    offsets=[struct.unpack_from('<I',data,k*4)[0] for k in range(4)]+[len(data)]
    records=[]
    for bank in range(4):
        p=offsets[bank];group=[]
        for _ in range(count):
            start=p;direct=data[p];p+=5+samples*(2 if bank else 1)
            group.append(data[start:p])
        if p!=offsets[bank+1]:raise ValueError('Invalid terrain bank boundary')
        records.append(group)
    return palettes,count,records


def append_tiles(data,images,flags):
    palettes,count,banks=tile_records(data)
    first=struct.unpack_from('<I',data)[0]
    prefix=bytearray(data[16:first]);struct.pack_into('<H',prefix,1,count+len(images))
    maskpos=21+palettes*1536
    mask=[struct.unpack_from('<HBB',data,maskpos+y*4) for y in range(64)]
    palette=struct.unpack_from('<256H',data,21)
    for image,source_flags in zip(images,flags):
        colors=[]
        for y,(_,x,n) in enumerate(mask):colors.extend(image.getpixel((x+dx,y)) for dx in range(n))
        for bank in range(4):
            f=bytearray(source_flags);f[0]=1 if bank else 0;f[1]=0
            raw=(struct.pack('<4096H',*(packed_color(c,bank) for c in colors)) if bank else bytes(nearest_index(c,palette) for c in colors))
            banks[bank].append(bytes(f)+raw)
    at=16+len(prefix);offsets=[];payload=[]
    for bank in banks:
        raw=b''.join(bank);offsets.append(at);at+=len(raw);payload.append(raw)
    return struct.pack('<4I',*offsets)+prefix+b''.join(payload)


def append_thumbnails(data,images):
    """Append indexed editor IMG groups with a dedicated shared RGB palette."""
    count,palettes=struct.unpack_from('<HH',data)
    thumbs=[]
    for image in images:
        thumb=Image.new('RGB',(160,80))
        small=image.resize((160,80),Image.Resampling.LANCZOS)
        thumb.paste(small,(0,0),small.getchannel('A'));thumbs.append(thumb)
    strip=Image.new('RGB',(160,80*len(thumbs)))
    for i,thumb in enumerate(thumbs):strip.paste(thumb,(0,i*80))
    indexed=strip.quantize(colors=256,method=Image.Quantize.MEDIANCUT)
    rgb=indexed.getpalette();palette=bytearray()
    for i in range(256):palette+=bytes((rgb[i*3+2],rgb[i*3+1],rgb[i*3],0))
    records=[]
    for i in range(len(thumbs)):
        pixels=indexed.crop((0,i*80,160,(i+1)*80)).tobytes()
        records.append(struct.pack('<6HBB4H',0,1,0,0,0,0,palettes,0,160,80,80,40)+pixels)
    old_palette_end=4+palettes*1024
    output=struct.pack('<HH',count+len(images),palettes+1)+data[4:old_palette_end]+palette+data[old_palette_end:]+b''.join(records)
    return output,count
