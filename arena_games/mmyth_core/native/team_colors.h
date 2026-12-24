// Player colours chosen in the game room (the screen where nation and alliance are set).
//
// How the game colours a player. Sprites paint the player's colour with palette indices 237..239.
// For owner slot s the draw functions translate every index through the 256-byte table
// 4D893C + s*256, which is the identity except for those three: slot 0 keeps 237..239 (blue),
// 1 -> 234.. (red), 2 -> 219.. (orange), 3 -> 222.. (purple), 4 -> 225.. (cyan), 5 -> 228..
// (yellow), 6 -> 231.. (green), 7 -> 216.. (white). Start-up (004724C0 -> 0041C120) derives three
// more tables from it, once: nine brightness levels at 64CD00 + (s*9 + level)*256 (0041BD40) and
// two highlights at 4E9B00 / 4EA300 + s*256 (0041BE30, 0041BEC0). The minimap dot (004172E0) takes
// its colour from eight immediates: mov byte [esp+s], EF EB 87 E0 E3 E6 E9 FB. Nothing in the
// simulation reads any of this, so a colour is drawing only.
//
// The room. yfnt\titlelobby.spr already shows a "colour" column: eight dots at (176, 41 + 24*row),
// one per slot, in the fixed order above. The background is drawn by 4B0D30 at 0043B8EE while the
// back surface is locked (bits [115F80C], pitch [115E308]). The call is wrapped: afterwards the
// dot of the colour a slot holds is copied over the dot of that slot. A click on a dot (read once
// a frame after the room's own step, 0043B6A0) moves to the next colour nobody else in the room holds. Slot rows: 79C5D0 + s*6, byte 0 = nation
// (0 empty, 6 closed); DirectPlay ids 79C5B0[s]; own slot [CBDC3C]; mouse D375B0/B4, button D375B8.
// The same screen sets up a single-player battle (word [4DECC0] != 0): there the choice is local.
//
// Everybody sees the same colours. The host owns the table. Unknown message types make the game
// show a message box (00487D02), so the table travels in the game's own ping, type 0x108
// ({0x108, clock, 4, sender slot}, 16 bytes; the room pings once a second, 0043C8C2): the host
// broadcasts a ping with the eight colours appended, other players send theirs to the host with
// the wanted colour appended. A game without this code treats both as a plain ping: a player
// answers with a pong and the host ignores pings (00485A00). A request goes to the host only -
// broadcast, it would make the other players answer with pongs carrying the wrong clock, which
// the host averages into its ping (00485970). The host's id is the sender of its colour ping, so
// with a host that has no such code the dots simply cannot be clicked. The receiver 00487CD0 is
// wrapped at its two call sites (004B5109, 0048695E) and always runs afterwards.
//
// When they apply. Entering the room (0043B280) resets to the fixed order. Leaving it with "back"
// (0043B6A0 returns 2) resets again; starting (1) keeps the table for the battle, and the first
// frame outside a battle after it restores the fixed order (tick, from the main loop), so a
// campaign or a loaded game is never drawn with the colours of the last room.
namespace teamcolor{
// ---- rules (no game memory; tests/test_team_colors.py compiles this part on the host) ----
bool validColors(const uint8_t* c){unsigned seen=0;for(int i=0;i<8;++i){if(c[i]>7||(seen>>c[i]&1))return false;seen|=1u<<c[i];}return true;}
int holder(const uint8_t* c,int color){for(int i=0;i<8;++i)if(c[i]==color)return i;return -1;}
// The next colour for a slot: the first one after its own that no other player in the room holds.
int nextColor(const uint8_t* c,unsigned occupied,int slot){
 for(int k=1;k<8;++k){int color=(c[slot]+k)%8,h=holder(c,color);if(h<0||h==slot||!(occupied>>h&1))return color;}
 return c[slot];
}
// Gives the slot a colour; the empty slot that held it takes the old one, so the table stays a
// permutation. False when another player holds the colour.
bool assign(uint8_t* c,unsigned occupied,int slot,int color){
 if(slot<0||slot>7||color<0||color>7)return false;
 int h=holder(c,color);if(h==slot)return true;
 if(h<0||(occupied>>h&1))return false;
 c[h]=c[slot];c[slot]=(uint8_t)color;return true;
}
// Pixels of a dot: an ellipse inside the wooden ring (the ring is the same picture in every row).
bool inDot(int x,int dy){int dx2=2*x-353,dy2=2*dy;return dx2*dx2*324+dy2*dy2*441<=441*324;}
const int kDotLeft=166,kDotRight=187,kDotRows=8,kRowTop=41,kRowStep=24;
bool hitDot(int x,int y,int row){return x>=164&&x<=189&&y>=32+kRowStep*row&&y<=51+kRowStep*row;}
// ---- end of rules ----
const uint32_t kMagic=0x314c434d; // "MCL1"
#pragma pack(push,1)
struct Message{uint32_t type,clock,four,index,magic;uint8_t kind,slot,color,reserved;uint8_t colors[8];};
#pragma pack(pop)
const uint8_t kRamp[8]={237,234,219,222,225,228,231,216},kMapDot[8]={0xef,0xeb,0x87,0xe0,0xe3,0xe6,0xe9,0xfb};
uint8_t colorOf[8]={0,1,2,3,4,5,6,7};
struct{bool ok;uint8_t remap[8][3],levels[8][9][3],bright[8][3],light[8][3];}original;
bool ready=false,hostKnows=false,armed=false,inBattle=false,wasDown=false;
uint32_t hostId=0;DWORD lastBroadcast=0;
bool isIdentity(){for(int i=0;i<8;++i)if(colorOf[i]!=i)return false;return true;}
// The tables as start-up built them, taken while they still hold the fixed order.
bool snapshot(){
 if(original.ok)return true;
 bool built=false;
 for(int s=0;s<8;++s){
  for(int k=0;k<3;++k)if(mem<uint8_t>(0x4d893c+s*256+237+k)!=kRamp[s]+k)return false;
  if(mem<uint8_t>(0x4172e7+4+5*s)!=kMapDot[s]||mem<uint8_t>(0x4172e7+5*s)!=0xc6)return false;
  for(int l=0;l<9;++l)for(int k=0;k<3;++k)if(mem<uint8_t>(0x64cd00+(s*9+l)*256+237+k))built=true;
 }
 if(!built)return false; // start-up has not run yet
 for(int s=0;s<8;++s)for(int k=0;k<3;++k){
  original.remap[s][k]=mem<uint8_t>(0x4d893c+s*256+237+k);
  for(int l=0;l<9;++l)original.levels[s][l][k]=mem<uint8_t>(0x64cd00+(s*9+l)*256+237+k);
  original.bright[s][k]=mem<uint8_t>(0x4e9b00+s*256+237+k);original.light[s][k]=mem<uint8_t>(0x4ea300+s*256+237+k);
 }
 return original.ok=true;
}
void apply(){
 if(!snapshot())return;
 for(int s=0;s<8;++s){
  int c=colorOf[s];
  memcpy((void*)(0x4d893c+s*256+237),original.remap[c],3);
  for(int l=0;l<9;++l)memcpy((void*)(0x64cd00+(s*9+l)*256+237),original.levels[c][l],3);
  memcpy((void*)(0x4e9b00+s*256+237),original.bright[c],3);memcpy((void*)(0x4ea300+s*256+237),original.light[c],3);
  uint8_t* dot=(uint8_t*)(0x4172e7+4+5*s);
  if(*dot!=kMapDot[c]){DWORD old;if(VirtualProtect(dot,1,PAGE_EXECUTE_READWRITE,&old)){*dot=kMapDot[c];DWORD ignored;VirtualProtect(dot,1,old,&ignored);FlushInstructionCache(GetCurrentProcess(),dot,1);}}
 }
}
void reset(){bool changed=!isIdentity();for(int i=0;i<8;++i)colorOf[i]=(uint8_t)i;if(changed)apply();}
bool localGame(){return mem<uint16_t>(0x4decc0)!=0;}
bool online(){return !localGame()&&mem<void*>(0xd37d00)!=nullptr;}
bool isHost(){return ((int(__cdecl*)())0x486a50)()==1;}
int ownSlot(){return mem<int32_t>(0xcbdc3c);}
unsigned occupied(){unsigned m=0;for(int i=0;i<8;++i){uint8_t nation=mem<uint8_t>(0x79c5d0+i*6);if(nation&&nation!=6)m|=1u<<i;}return m;}
void send(uint32_t to,uint32_t flags,uint8_t kind,int slot,int color){
 Message m{0x108,mem<uint32_t>(0xb60cf8),4,(uint32_t)ownSlot(),kMagic,kind,(uint8_t)slot,(uint8_t)color,0,{}};memcpy(m.colors,colorOf,8);
 ((int(__thiscall*)(void*,uint32_t,uint32_t,void*,uint32_t))0x486c80)((void*)0x79c518,to,flags,&m,sizeof m);
}
// guaranteed: a change must reach everybody; the once-a-second repeat is for players who join.
void broadcast(bool guaranteed){if(online()&&isHost()){send(0,guaranteed?1:0,1,0,0);lastBroadcast=GetTickCount();}}
void received(const Message& m,uint32_t from){
 if(!online()||!from)return;
 if(m.kind==1&&!isHost()){
  if(!validColors(m.colors))return;
  hostId=from;hostKnows=true;
  if(memcmp(colorOf,m.colors,8)){memcpy(colorOf,m.colors,8);apply();}
 }else if(m.kind==2&&isHost()){
  int slot=-1;for(int i=0;i<8;++i)if(mem<uint32_t>(0x79c5b0+i*4)==from)slot=i; // the sender's own slot, whatever it wrote
  if(slot<0)return;
  if(assign(colorOf,occupied(),slot,m.color))apply();
  broadcast(true);
 }
}
int __cdecl onMessage(void* data,uint32_t size,uint32_t from,uint32_t to){
 if(data&&size>=sizeof(Message)){const Message* m=(const Message*)data;if(m->type==0x108&&m->magic==kMagic)received(*m,from);}
 return ((int(__cdecl*)(void*,uint32_t,uint32_t,uint32_t))0x487cd0)(data,size,from,to);
}
void clicked(int row){
 unsigned present=occupied();int me=ownSlot();
 if(!(present>>row&1))return;
 bool local=localGame(),host=local||isHost();
 // Own colour; whoever sets the room up also colours the computer players.
 bool allowed=row==me||(host&&(local||!mem<uint32_t>(0x79c5b0+row*4)));
 if(!allowed)return;
 int color=nextColor(colorOf,present,row);if(color==colorOf[row])return;
 if(host){if(assign(colorOf,present,row,color)){apply();broadcast(true);}}
 else if(hostKnows&&hostId)send(hostId,1,2,row,color);
}
// Input and the host's repeat, once a frame while the room stays open (not while the surface is locked).
void roomInput(){
 if(!snapshot())return;
 bool down=mem<int32_t>(0xd375b8)!=0;
 if(down&&!wasDown){int x=mem<int32_t>(0xd375b0),y=mem<int32_t>(0xd375b4);for(int row=0;row<kDotRows;++row)if(hitDot(x,y,row)){clicked(row);break;}}
 wasDown=down;
 if(online()&&isHost()&&GetTickCount()-lastBroadcast>=1000)broadcast(false);
}
// Right after the background went into the locked back surface: show each slot's colour on its dot.
void roomDots(){
 if(isIdentity()||mem<int32_t>(0x115e2fc)!=640||mem<int32_t>(0x115e300)!=480||mem<int32_t>(0x115e2f8+0x18)!=1)return;
 uint8_t* bits=mem<uint8_t*>(0x115f80c);int pitch=mem<int32_t>(0x115e308);
 if(!bits||pitch<640)return;
 static uint8_t dots[8][17][kDotRight-kDotLeft+1];
 for(int row=0;row<kDotRows;++row)for(int dy=-8;dy<=8;++dy)memcpy(dots[row][dy+8],bits+(kRowTop+kRowStep*row+dy)*pitch+kDotLeft,kDotRight-kDotLeft+1);
 for(int row=0;row<kDotRows;++row){
  int color=colorOf[row];if(color==row)continue;
  for(int dy=-8;dy<=8;++dy){uint8_t* line=bits+(kRowTop+kRowStep*row+dy)*pitch;for(int x=kDotLeft;x<=kDotRight;++x)if(inDot(x,dy))line[x]=dots[color][dy+8][x-kDotLeft];}
 }
}
void __fastcall roomBackground(void* self,void*,int x,int y,int w,int h,void* picture){
 ((void(__thiscall*)(void*,int,int,int,int,void*))0x4b0d30)(self,x,y,w,h,picture);
 roomDots();
}
void __cdecl roomEnter(){
 hostKnows=false;hostId=0;armed=false;inBattle=false;wasDown=true;lastBroadcast=0;reset();
 ((void(__cdecl*)())0x43b280)();
}
int __cdecl roomStep(){
 int result=((int(__cdecl*)())0x43b6a0)();
 if((int16_t)result==1)armed=true;else if((int16_t)result==2)reset();else roomInput();
 return result;
}
// Every pass of the main loop: put the fixed order back once the battle that was started from
// the room is over.
void tick(){
 if(!armed)return;
 uint16_t state=mem<uint16_t>(0x4dec90);
 bool battle=state==3||state==22||state==23||state==0x18||state==0x1a||state==0x1c||state==0x1d;
 if(battle)inBattle=true;else if(inBattle){armed=inBattle=false;reset();}
}
bool callsTo(uintptr_t site,uintptr_t target){return mem<uint8_t>(site)==0xe8&&site+5+mem<int32_t>(site+1)==target;}
bool install(){
 if(ready)return true;
 if(!callsTo(0x43b8ee,0x4b0d30)||!callsTo(0x472430,0x43b280)||!callsTo(0x472440,0x43b6a0)||!callsTo(0x4b5109,0x487cd0)||!callsTo(0x48695e,0x487cd0))return false;
 if(memcmp((void*)0x4172e0,"\x83\xec\x08\x0f\xbe\x41\x76\xc6\x44\x24\x00\xef",12)||memcmp((void*)0x41730f,"\x8a\x44\x04\x00\x83\xc4\x08\xc3",8))return false;
 for(int s=0;s<8;++s)for(int k=0;k<3;++k)if(mem<uint8_t>(0x4d893c+s*256+237+k)!=kRamp[s]+k)return false;
 struct{uintptr_t site;void* hook;}calls[]={{0x43b8ee,(void*)roomBackground},{0x472430,(void*)roomEnter},{0x472440,(void*)roomStep},{0x4b5109,(void*)onMessage},{0x48695e,(void*)onMessage}};
 for(auto& c:calls){uint8_t code[5]={0xe8};mem<int32_t>((uintptr_t)code+1)=(int32_t)((uintptr_t)c.hook-c.site-5);if(!patch(c.site,code,5))return false;}
 return ready=true;
}
}
bool installTeamColors(){return teamcolor::install();}
