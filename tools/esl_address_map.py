"""천년의신화 엔진(1000year native)이 쓰는 MMyth.exe 주소를 [ESL]Syw2plus.exe 의 같은 자리로 대응시킨다 (자동, 검증 전).
명령어 모양(주소를 N 으로 바꾼 것) 6~16개 묶음이 ESL 쪽에 한 곳만 있으면 대응, 데이터 주소는 그 주소를 쓰는 명령어의 대응으로 투표.
먼저 /tmp/esl/match.py 처럼 ins.pkl 을 만든다 — 사용: python tools/esl_address_map.py (MMyth·ESL exe 경로는 아래에서 고침).
결과: arena_games/esl_probe/mmyth_to_esl.json (2026-12-11, ESL exe SHA-256 66a8d235…)."""
import pickle,re,collections,sys,glob,json
na,aa,nb,ab=pickle.load(open('ins.pkl','rb'))
import pefile,capstone
md=capstone.Cs(3,4); md.skipdata=True; md.detail=False
def load(p):
    pe=pefile.PE(p); t=[s for s in pe.sections if s.Name.startswith(b'.text')][0]
    base=pe.OPTIONAL_HEADER.ImageBase+t.VirtualAddress
    return [i for i in md.disasm(t.get_data(),base) if i.mnemonic!='.byte']
A=load('/mnt/user-data/uploads/MMyth107_Win_231023/MMyth.exe'); B=load('/mnt/user-data/uploads/[ESL]Syw2plus/[ESL]Syw2plus.exe')
ia={i.address:k for k,i in enumerate(A)}
def build(K):
    d=collections.defaultdict(list)
    for j in range(len(nb)-K): d[tuple(nb[j:j+K])].append(j)
    return d
idx={K:build(K) for K in (6,8,12,16)}
def code_map(a):
    # exact instruction start
    if a not in ia: return None,'notinsn'
    k=ia[a]
    for K in (8,12,16,6):
        for off in range(0,6):   # allow match starting before target
            s=k-off
            if s<0: continue
            h=idx[K].get(tuple(na[s:s+K]),[])
            if len(h)==1: return B[h[0]+off].address,f'K{K}-{off}'
    return None,'nomatch'
# data refs: find instructions in A mentioning addr
refs=collections.defaultdict(list)
for k,i in enumerate(A):
    for m in re.findall(r'0x([0-9a-f]{6,7})\b',i.op_str):
        refs[int(m,16)].append(k)
def data_map(a):
    votes=collections.Counter()
    for k in refs.get(a,[])[:40]:
        bj,_=code_map(A[k].address)
        if bj is None: continue
        jb=[j for j,i in enumerate(B) if i.address==bj]
        if not jb: continue
        ib=B[jb[0]]
        ma=re.findall(r'0x[0-9a-f]+',A[k].op_str); mb=re.findall(r'0x[0-9a-f]+',ib.op_str)
        if len(ma)==len(mb):
            for x,y in zip(ma,mb):
                if int(x,16)==a: votes[int(y,16)]+=1
    return votes.most_common(2)
addrs=sorted(set(int(x,16) for f in glob.glob('/home/claude/1000year/native/*.[ch]*') for x in re.findall(r'0x([4-9a-fA-F][0-9a-fA-F]{5})\b',open(f,errors='ignore').read())))
res={}
for a in addrs:
    c,how=code_map(a)
    if c: res[hex(a)]=(hex(c),how); continue
    v=data_map(a)
    res[hex(a)]=(hex(v[0][0]) if v else None,'data'+str(v))
json.dump(res,open('map.json','w'),indent=0)
ok=sum(1 for v in res.values() if v[0]); print(ok,len(res))
for k,v in res.items():
    if not v[0]: print(k,v)
