// Hash-locked Millennium Myth 1.070KR command replay adapter.
// Addresses were inspected in this executable; no addresses from reference games.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
#include <string>
#include <algorithm>
#include <cmath>
#include <dshow.h>

// DirectPlay relay (mmp2p.c, a C translation unit of this DLL).
extern "C" int mmp2p_start_with(const char* directory,const char* server,int port,int log);

namespace {
#include "text_mask.h"
template<class T> T& mem(uintptr_t p) {return *reinterpret_cast<T*>(p);}
struct State {uint32_t tick,seed,units,hash;};
struct Packet {uint8_t bytes[104];};
struct Command {uint32_t player; Packet packet;};
struct Frame {State before,after; uint32_t result,count;};
static_assert(sizeof(Frame)==40,"wire format");
std::wstring root;
// A game process can play several battles. Each recording gets its own session folder: the
// first one is the launcher's (root), the following ones are root-2, root-3, ... next to it
// (see nextRecording). recordRoot is where the current recording and its status are written.
std::wstring recordRoot;unsigned recordings=0;
const std::wstring& recordDir(){return recordRoot.empty()?root:recordRoot;}   // empty = the launcher's folder
bool playback=false,active=false,failed=false,privateSave=false,inside=false;
bool completed=false,hudOnly=false;
#include "battle_music.h"
bool dispatchEntered=false;
FILE* output=nullptr;
std::vector<Command> commands;
std::vector<uint8_t> input;
struct CodeEdit {uintptr_t where;std::vector<uint8_t> before;};
std::vector<CodeEdit> edits;
size_t cursor=8;
Frame frame{};
void* advance=nullptr;
uint32_t dispatchResult=1;
uint32_t frames=0;
DWORD lastControl=0;
bool paused=false,stepping=false;
uint32_t speedKeys=0;
uint32_t tickMilliseconds=60,speed=150; // percent: 150 means 1.5x
void setSpeedKeys(uint32_t down){uint32_t pressed=down&~speedKeys;speedKeys=down;if(pressed&1)speed=150;if(pressed&2)speed=200;if(pressed&4)speed=400;}
int64_t playbackClock=0,clockFrequency=0;
int64_t counterNow(){LARGE_INTEGER value;QueryPerformanceCounter(&value);return value.QuadPart;}
int64_t framePeriod(){return clockFrequency*tickMilliseconds*100/(1000*speed);}
#ifdef MYTH_PERF_TEST
#include "render_profile.h"
#endif
char checkpoint[MAX_PATH]{};
WNDPROC previousWindowProc=nullptr;
void writeSpeed(){FILE* f=_wfopen((root+L"\\control.txt").c_str(),L"wb");if(f){if(speed==150)fputs("speed1.5",f);else fprintf(f,"speed%u",speed/100);fclose(f);}}
LRESULT CALLBACK replayWindowProc(HWND window,UINT message,WPARAM key,LPARAM data){
 if(playback&&!mem<uint32_t>(0xb9022c)&&(message==WM_KEYDOWN||message==WM_KEYUP)){
  unsigned value=key=='1'||key==VK_NUMPAD1?1:key=='2'||key==VK_NUMPAD2?2:key=='4'||key==VK_NUMPAD4?4:0;
  if(value){if(message==WM_KEYDOWN){speed=value==1?150:value*100;writeSpeed();}return 0;}
 }
 return CallWindowProcA(previousWindowProc,window,message,key,data);
}
// Status files are written under one lock. Final states (COMPLETE/ERROR) are
// written at once; periodic progress goes through a worker thread so file
// creation and antivirus scans on close never stall the game thread, and a
// late progress line can never overwrite a final state.
struct StatusLock {CRITICAL_SECTION section;StatusLock(){InitializeCriticalSection(&section);}} statusLockStorage;
CRITICAL_SECTION& statusLock=statusLockStorage.section;bool statusFinal=false;
void writeStatus(const char* message){
 std::wstring path=recordDir()+L"\\status.txt";
 HANDLE f=CreateFileW(path.c_str(),GENERIC_WRITE,FILE_SHARE_READ|FILE_SHARE_WRITE,nullptr,CREATE_ALWAYS,0,nullptr);
 if(f!=INVALID_HANDLE_VALUE){DWORD n;WriteFile(f,message,(DWORD)strlen(message),&n,nullptr);CloseHandle(f);}
}
void status(const char* message) {
 EnterCriticalSection(&statusLock);
 if(!strcmp(message,"COMPLETE")||!strncmp(message,"ERROR",5))statusFinal=true;
 writeStatus(message);LeaveCriticalSection(&statusLock);
}
char pendingProgress[80]{};HANDLE progressEvent=nullptr;volatile LONG progressThread=0;
DWORD WINAPI progressWorker(void*){
 for(;;){
  WaitForSingleObject(progressEvent,INFINITE);char text[80];
  EnterCriticalSection(&statusLock);memcpy(text,pendingProgress,sizeof(text));
  if(!statusFinal&&text[0])writeStatus(text);LeaveCriticalSection(&statusLock);
 }
}
void progressStatus(const char* message){
 EnterCriticalSection(&statusLock);strncpy_s(pendingProgress,message,_TRUNCATE);LeaveCriticalSection(&statusLock);
 if(InterlockedCompareExchange(&progressThread,1,0)==0){
  progressEvent=CreateEventW(nullptr,FALSE,FALSE,nullptr);
  HANDLE thread=progressEvent?CreateThread(nullptr,0,progressWorker,nullptr,0,nullptr):nullptr;
  if(thread){SetThreadPriority(thread,THREAD_PRIORITY_BELOW_NORMAL);CloseHandle(thread);}
  else{if(progressEvent){CloseHandle(progressEvent);progressEvent=nullptr;}InterlockedExchange(&progressThread,0);status(message);return;}
 }
 SetEvent(progressEvent);
}
void fail(const char* message){failed=true;status(message);}
uint32_t hashBytes(uint32_t h,const void* data,size_t size){auto p=(const uint8_t*)data;while(size--){h^=*p++;h*=16777619;}return h;}
State snapshot(){
 State s{mem<uint32_t>(0xa6ea50),mem<uint32_t>(0xa6ea5c),0,2166136261u};
 for(uint32_t id=1;id<1200;++id){
  auto type=mem<uint16_t>(0xa79620+id*2);if(!type)continue;
  uintptr_t u=0x7ca6e8+id*2308;
  s.units++;s.hash=hashBytes(s.hash,&id,4);s.hash=hashBytes(s.hash,&type,2);
  for(auto span: {std::pair<uint32_t,uint32_t>{0x75,2},{0x9c,4},{0x290,4},{0x29c,4},{0x2a8,4},{0x388,12},{0x63c,4}})
   s.hash=hashBytes(s.hash,(void*)(u+span.first),span.second);
 }
 for(unsigned player=0;player<8;++player){
  uintptr_t p=0xb137bc+player*0x33d4;
  s.hash=hashBytes(s.hash,(void*)(p+0x14),12);
  s.hash=hashBytes(s.hash,(void*)(p+0x1b5c),8);
 }
 return s;
}
bool equal(const State&a,const State&b){return !memcmp(&a,&b,sizeof(a));}
// Reveal only while deriving or drawing observer visuals. Restore the original
// simulation visibility planes before any command/AI update or state check.
uint8_t savedVisibility[8*0x6400],savedDerivedVisibility[0xc800];unsigned revealDepth=0;
int16_t savedDayPhase=0;
struct ObserverView {
 bool enabled;
 ObserverView():enabled(playback&&(active||completed)&&!failed){if(enabled&&revealDepth++==0){
  memcpy(savedVisibility,(void*)0xa7d4a6,sizeof(savedVisibility));memset((void*)0xa7d4a6,0,sizeof(savedVisibility));
  // Phase zero is the daylight render variant. Tile buffers CAA234/CAA238
  // contain terrain data, not observer visibility, and must remain untouched.
  memcpy(savedDerivedVisibility,(void*)0xaaf4a6,sizeof(savedDerivedVisibility));memset((void*)0xaaf4a6,0,sizeof(savedDerivedVisibility));
  savedDayPhase=mem<int16_t>(0xb2d85e);mem<int16_t>(0xb2d85e)=0;
 }}
 ~ObserverView(){if(enabled&&--revealDepth==0){memcpy((void*)0xa7d4a6,savedVisibility,sizeof(savedVisibility));memcpy((void*)0xaaf4a6,savedDerivedVisibility,sizeof(savedDerivedVisibility));mem<int16_t>(0xb2d85e)=savedDayPhase;}}
};
// Per-unit visibility is cached separately from terrain fog. Limit the override
// to rendering so combat, AI and the recorded player vision remain unchanged.
uint32_t observerDrawn[8]{},positionalSounds=0,resourceCommits=0;
struct ObserverUnits {
 struct Saved {uintptr_t unit;uint8_t visible;uint32_t drawn;};
 std::vector<Saved> saved;
 ObserverUnits(){if(!playback||(!active&&!completed)||failed)return;
  for(unsigned id=1;id<1200;++id){uintptr_t u=0x7ca6e8+id*2308;
   if(!mem<uint16_t>(0xa79620+id*2)||mem<int32_t>(u+0x9c)<=0||mem<uint8_t>(u+0x324)!=1||mem<uint8_t>(u+0x76)>=8)continue;
   saved.push_back({u,mem<uint8_t>(u+0x1c),mem<uint32_t>(u+0x60)});
   mem<uint8_t>(u+0x1c)=1;mem<uint32_t>(u+0x60)=mem<uint32_t>(0xa6ea50)-1;
  }
 }
 ~ObserverUnits(){for(const auto& v:saved){if(mem<uint32_t>(v.unit+0x60)==mem<uint32_t>(0xa6ea50)&&mem<uint8_t>(v.unit+0x76)<8)++observerDrawn[mem<uint8_t>(v.unit+0x76)];mem<uint8_t>(v.unit+0x1c)=v.visible;mem<uint32_t>(v.unit+0x60)=v.drawn;}}
};
// The original queue carries positional combat effects as well as UI alerts.
// Keep positional sounds; only suppress non-positional observer notifications.
uint32_t hiddenAudioEvents=0,effectPlays=0,playingEffects=0,heroEffectsSkipped=0;
constexpr uintptr_t soundVisibilitySites[]={0x40338f,0x45fe7d,0x4032d8,0x403860,0x40399c,0x403a41,0x403bae,0x403e94,0x403f3d,0x403fe6,0x40409d,0x404146,0x4041ef,0x404374,0x404460,0x40472e,0x40482f,0x4048c2,0x405f76,0x4067bd,0x4094a8,0x40c516,0x40c621,0x40de3f,0x416a43,0x41920a,0x42df51,0x42e0b2,0x4589bb,0x45feaf,0x463e47};
int __fastcall observerSoundVisible(void* self,void*,int x,int y){
 int hidden=((int(__thiscall*)(void*,int,int))0x42bc80)(self,x,y);
 if(!playback||failed)return hidden;
 int radius=mem<int32_t>(0x115e2fc)>640?24:17;
 if(abs((int16_t)x-mem<int32_t>(0xca98ec))>radius||abs((int16_t)y-mem<int32_t>(0xca98f0))>radius)return 1;
 if(hidden)++hiddenAudioEvents;return 0;
}
int __fastcall observerWavePlay(void* self,void*,int handle){
 int result=((int(__thiscall*)(void*,int))0x4b8800)(self,handle);++effectPlays;
 if(((int(__thiscall*)(void*,int))0x4b8710)(self,handle)==1)++playingEffects;return result;
}
uintptr_t heroEffectContinue=0x4905d6;
__declspec(naked) void observerEffectDraw(){__asm {
 mov eax,[esp+4]
 cmp eax,150
 jae original
 imul eax,eax,68
 cmp word ptr [eax+0xd41272],29
 jne original
 inc dword ptr [heroEffectsSkipped]
 mov eax,1
 ret
 original:
 mov eax,[esp+4]
 mov ecx,eax
 jmp [heroEffectContinue]
}}
uintptr_t soundQueueContinue=0x433567;
__declspec(naked) void observerSoundQueue(){__asm {
 cmp word ptr [esp+4],21
 je suppressed
 cmp word ptr [esp+8],0
 jne original
 cmp word ptr [esp+12],0
 jne original
 suppressed:
 mov eax,1
 ret
 original:
 inc dword ptr [positionalSounds]
 mov dx,word ptr ds:[0x6672a6]
 jmp [soundQueueContinue]
}}
struct PlayerResources {unsigned slot;int rice,wood,population,limit;wchar_t name[32];};
std::vector<PlayerResources> playerResources(){
 std::vector<PlayerResources> rows;
 for(unsigned i=0;i<8;++i){uintptr_t p=0xb137bc+i*0x33d4;unsigned nation=mem<uint8_t>(p);if(!nation||nation==6)continue;
  PlayerResources r{i,mem<int32_t>(p+0x14),mem<int32_t>(p+0x18),mem<int16_t>(p+0x1b5c)+mem<int32_t>(p+0x1c),mem<int16_t>(p+0x1b62),{}};
  char name[16]{};memcpy(name,(void*)(0x7a0d38+i*15),15);
  MultiByteToWideChar(949,0,name,-1,r.name,32);rows.push_back(r);
 }return rows;
}
// Resource text never passes through the palettized surface's GDI DC. Rasterize
// a binary mask, then apply palette indices to the actual native frame once.
std::vector<uint8_t> resourceUnderlay;void* resourceSurface=nullptr;
int resourceLeft=0,resourceWidth=0;
bool lockSurface(void* surface,uint8_t* desc){
 memset(desc,0,124);mem<uint32_t>((uintptr_t)desc)=124;
 return SUCCEEDED(((HRESULT(WINAPI*)(void*,RECT*,void*,DWORD,HANDLE))(*(void***)surface)[25])(surface,nullptr,desc,1,nullptr));
}
void unlockSurface(void* surface){((HRESULT(WINAPI*)(void*,RECT*))(*(void***)surface)[32])(surface,nullptr);}
void restoreResources(){
 if(!resourceSurface||resourceUnderlay.empty())return;
 uint8_t desc[124];if(lockSurface(resourceSurface,desc)){
  auto target=mem<uint8_t*>((uintptr_t)desc+36);int pitch=mem<int32_t>((uintptr_t)desc+16);
  if(target&&pitch>=resourceLeft+resourceWidth)for(int y=0;y<148;++y)memcpy(target+(y+32)*pitch+resourceLeft,resourceUnderlay.data()+y*resourceWidth,resourceWidth);
  unlockSurface(resourceSurface);
 }resourceSurface=nullptr;resourceUnderlay.clear();
}
void drawResources(){
 if(!playback||(!active&&!completed)||failed||mem<int32_t>(0x115e304)!=8)return;
 void* surface=mem<void*>(0x65181c);int width=mem<int32_t>(0x115e2fc);if(!surface||width<434||width>8192)return;
 restoreResources();
 std::vector<TextRun> runs;auto text=[&](int x,int y,const wchar_t* value){runs.push_back({x,y,value});};
 text(0,2,L"플레이어");text(150,2,L"쌀");text(235,2,L"나무");text(320,2,L"전비");
 int y=18;for(const auto& r:playerResources()){
  wchar_t label[64],value[64];swprintf_s(label,L"P%u %s",r.slot+1,r.name);text(0,y,label);
  swprintf_s(value,L"%d",r.rice);text(150,y,value);swprintf_s(value,L"%d",r.wood);text(235,y,value);swprintf_s(value,L"%d/%d",r.population,r.limit);text(320,y,value);y+=16;
 }if(!resourceMask.update(runs))return;
 uint8_t desc[124];if(lockSurface(surface,desc)){
  auto target=mem<uint8_t*>((uintptr_t)desc+36);int pitch=mem<int32_t>((uintptr_t)desc+16);
  resourceLeft=width-430;resourceWidth=430;
  if(target&&pitch>=width){resourceUnderlay.resize(430*148);
   for(int row=0;row<148;++row)memcpy(resourceUnderlay.data()+row*430,target+(row+32)*pitch+resourceLeft,430);
   resourceMask.paint(target,pitch,resourceLeft,32);resourceSurface=surface;++resourceCommits;
#ifdef MYTH_OBSERVER_CAMERA_TEST
   static unsigned missing=0;for(const auto& pixel:resourceMask.pixels)if(target[(pixel.y+32)*pitch+resourceLeft+pixel.x]!=pixel.color)++missing;
   if(resourceCommits%60==0){FILE* f=_wfopen((root+L"\\observer-validation.txt").c_str(),L"wb");if(f){fprintf(f,"presentedPanels=%u missingGlyphPixels=%u panelLeft=%d screenWidth=%d\n",resourceCommits,missing,resourceLeft,width);fprintf(f,"hiddenAudio=%u waveCalls=%u playingEffects=%u heroEffectsSkipped=%u\n",hiddenAudioEvents,effectPlays,playingEffects,heroEffectsSkipped);for(unsigned i=0;i<8;++i)fprintf(f,"P%u draws=%u\n",i+1,observerDrawn[i]);fclose(f);}}
#endif
  }unlockSurface(surface);
 }
}
// Keep the native map traversal/depth order, but draw observer sprites using
// the owner's daylight palette, bypassing the local-player cached fog tint.
bool observerUnitEligible(uintptr_t u){return mem<int32_t>(u+0x9c)>0&&mem<uint8_t>(u+0x324)==1&&mem<uint8_t>(u+0x76)<8;}
// The minimap plots a unit (0049DA70 -> 00463330) only while its local-player
// flag +20 is 1. The placement update (004182D7..00418372) derives that flag
// from the recorder's fog, so enemy dots vanished outside that player's vision,
// most visibly at night. Set it for the minimap/selection stage only.
struct ObserverDots {
 struct Saved {uintptr_t unit;uint32_t shown;};
 std::vector<Saved> saved;
 ObserverDots(){if(!playback||(!active&&!completed)||failed)return;
  for(unsigned id=1;id<1200;++id){uintptr_t u=0x7ca6e8+id*2308;
   if(!mem<uint16_t>(0xa79620+id*2)||!observerUnitEligible(u))continue;
   saved.push_back({u,mem<uint32_t>(u+0x20)});mem<uint32_t>(u+0x20)=1;
  }
 }
 ~ObserverDots(){for(const auto& v:saved)mem<uint32_t>(v.unit+0x20)=v.shown;}
};
// Player names (8 x 15 bytes at 7A0D38) are not part of a save. The native
// loader (0048DA02) resets every slot to the "computer" label and then writes
// the local profile name into slot 0, so a replay showed opponents as computers.
// Record the table when a recording starts and put it back after the restore.
bool playerPresent(unsigned slot){unsigned nation=mem<uint8_t>(0xb137bc+slot*0x33d4);return nation&&nation!=6;}
bool playerHuman(unsigned slot){return playerPresent(slot)&&!mem<uint8_t>(0xb137bc+slot*0x33d4+2);}
void saveNames(){FILE* f=_wfopen((recordDir()+L"\\names.bin").c_str(),L"wb");if(f){fwrite((void*)0x7a0d38,1,120,f);fclose(f);}}
void restoreNames(){
 uint8_t names[120];bool recorded=false;FILE* f=_wfopen((root+L"\\names.bin").c_str(),L"rb");
 if(f){recorded=fread(names,1,120,f)==120;fclose(f);}
 unsigned humans=0;for(unsigned i=0;i<8;++i)if(playerHuman(i))++humans;
 for(unsigned i=0;i<8;++i){char* name=(char*)(0x7a0d38+i*15);
  if(recorded){if(names[i*15]){memcpy(name,names+i*15,15);name[14]=0;}continue;}
  // Recordings made before names were stored: the loader's slot-0 name is only
  // right when one human played. Label several humans by slot (CP949 text).
  if(humans>1&&playerHuman(i))sprintf_s(name,15,"\xc7\xc3\xb7\xb9\xc0\xcc\xbe\xee %u",i+1);
 }
}
uint32_t __fastcall observerUnitSprite(void* self,void*){
 uintptr_t u=(uintptr_t)self;
 if(!playback||(!active&&!completed)||failed||!observerUnitEligible(u))return ((uint32_t(__thiscall*)(void*))0x4069b0)(self);
 uint8_t dirty=mem<uint8_t>(u+0x28);mem<uint8_t>(u+0x28)=1;
 ((void(__thiscall*)(void*))0x45e0a0)(self);mem<uint8_t>(u+0x28)=dirty;((void(__thiscall*)(void*))0x416fb0)(self);
 uint32_t result=((uint32_t(__thiscall*)(void*))0x4069b0)(self);
 int sprite=mem<int32_t>(u+0x30),animation=mem<int32_t>(u+0x34);unsigned owner=mem<uint8_t>(u+0x76);
 if(sprite>0&&sprite<260&&animation>=0&&animation<766&&((uint32_t(__cdecl*)(int))0x469bf0)(sprite)){
  auto draw=(void(__cdecl*)(int,int,int,int,int,int,const void*))(mem<int32_t>(u+0x298)==1?0x46a3d0:0x46a330);
  draw(mem<int16_t>(u+0x2c6),mem<int16_t>(u+0x2c8),mem<int32_t>(u+0x2cc),mem<int32_t>(u+0x2d0),sprite,animation,(void*)(0x64cd00+owner*9*256));
 }
 return result;
}
uint32_t __fastcall observerMapUnits(void* self,void*){
 uint32_t result=((uint32_t(__thiscall*)(void*))0x480850)(self);
 if(!playback||(!active&&!completed)||failed)return result;
 // Some unseen objects have no entry in the local player's map display lists.
 std::vector<uintptr_t> missing;
 for(unsigned id=1;id<1200;++id){uintptr_t u=0x7ca6e8+id*2308;
  if(!mem<uint16_t>(0xa79620+id*2)||!observerUnitEligible(u)||mem<uint32_t>(u+0x60)==mem<uint32_t>(0xa6ea50))continue;
  ((void(__thiscall*)(void*))0x416fb0)((void*)u);
  int x=mem<int16_t>(u+0x2c6),y=mem<int16_t>(u+0x2c8),w=mem<int32_t>(u+0x2cc),h=mem<int32_t>(u+0x2d0);
  if(w>0&&h>0&&x<mem<int32_t>(0x115e2fc)&&y<mem<int32_t>(0x115e300)&&x+w>0&&y+h>0)missing.push_back(u);
 }
 std::sort(missing.begin(),missing.end(),[](uintptr_t a,uintptr_t b){return mem<int16_t>(a+0x2c8)+mem<int32_t>(a+0x2d0)<mem<int16_t>(b+0x2c8)+mem<int32_t>(b+0x2d0);});
 for(uintptr_t u:missing)observerUnitSprite((void*)u,nullptr);
 return result;
}
// The timer follows simulation ticks, so pauses freeze it and replay speed
// advances the same match time faster without changing the displayed duration.
uint32_t timerTickStep=0,timerLastTick=0;
std::wstring elapsedLabel(uint32_t tick,uint32_t step){uint64_t seconds=(uint64_t)tick*step/1000;wchar_t value[64];if(seconds>=3600)swprintf_s(value,L"경과 %llu:%02llu:%02llu",seconds/3600,seconds/60%60,seconds%60);else swprintf_s(value,L"경과 %02llu:%02llu",seconds/60,seconds%60);return value;}
std::vector<uint8_t> timerUnderlay;void* timerSurface=nullptr;int timerLeft=0,timerTop=0;
void restoreTimer(){
 if(!timerSurface||timerUnderlay.empty())return;uint8_t desc[124];if(lockSurface(timerSurface,desc)){
  auto target=mem<uint8_t*>((uintptr_t)desc+36);int pitch=mem<int32_t>((uintptr_t)desc+16);
  if(target&&pitch>=timerLeft+150)for(int y=0;y<20;++y)memcpy(target+(timerTop+y)*pitch+timerLeft,timerUnderlay.data()+y*150,150);unlockSurface(timerSurface);
 }timerSurface=nullptr;timerUnderlay.clear();
}
void drawTimer(){
 if(mem<uint16_t>(0x4dec90)!=3||failed||mem<int32_t>(0x115e304)!=8)return;
 void* surface=mem<void*>(0x65181c);int width=mem<int32_t>(0x115e2fc);if(!surface||width<434||width>8192)return;
 uint32_t tick=mem<uint32_t>(0xa6ea50);
 if(!timerTickStep||tick<timerLastTick)timerTickStep=playback?tickMilliseconds:((uint32_t(__cdecl*)())0x466960)();timerLastTick=tick;
 auto label=elapsedLabel(tick,timerTickStep);restoreTimer();
 if(!timerMask.update({{0,0,label}}))return;
 timerLeft=width>=1024?width/2-54:8;timerTop=width>=1024?8:32;
 uint8_t desc[124];if(lockSurface(surface,desc)){auto target=mem<uint8_t*>((uintptr_t)desc+36);int pitch=mem<int32_t>((uintptr_t)desc+16);if(target&&pitch>=width){timerUnderlay.resize(150*20);for(int row=0;row<20;++row)memcpy(timerUnderlay.data()+row*150,target+(row+timerTop)*pitch+timerLeft,150);timerMask.paint(target,pitch,timerLeft,timerTop);timerSurface=surface;}unlockSurface(surface);}
}
uint32_t __fastcall observerFog(void* self,void*){ObserverView view;
#ifdef MYTH_PERF_TEST
 auto started=counterNow();
#endif
 auto result=((uint32_t(__thiscall*)(void*))0x47fa10)(self);
#ifdef MYTH_PERF_TEST
 profileRender(0,started);
#endif
 return result;}
uint32_t __cdecl observerBackground(){ObserverView view;
#ifdef MYTH_PERF_TEST
 static unsigned step=0;const unsigned ticks[]={40,200,400,600,800};const int positions[][2]={{100,18},{20,100},{0,0},{159,159},{75,50}};
 if(step<5&&mem<uint32_t>(0xa6ea50)>=ticks[step]){mem<int32_t>(0xb2d88c)=positions[step][0];mem<int32_t>(0xb2d890)=positions[step][1];mem<int32_t>(0xb2d888)=1;++step;}
#endif
#ifdef MYTH_OBSERVER_CAMERA_TEST
 static bool moved=false;if(!moved&&mem<uint32_t>(0xa6ea50)>10){moved=true;mem<int32_t>(0xb2d88c)=100;mem<int32_t>(0xb2d890)=18;mem<int32_t>(0xb2d888)=1;}
#endif
auto result=((uint32_t(__cdecl*)())0x46bda0)();return result;}
uint32_t __cdecl observerUnits(){ObserverView view;ObserverUnits units;auto result=((uint32_t(__cdecl*)())0x46be00)();return result;}
uint32_t __cdecl observerSelection(){ObserverView view;ObserverDots dots;auto result=((uint32_t(__cdecl*)())0x46bea0)();return result;}
// The unit under the cursor (0046D590, called once at 0046E3E0) skips unexplored
// tiles and units whose local visibility byte +1C is 0 (00463680), so enemy
// units and buildings could be clicked only inside the recorder's vision.
uint32_t __cdecl observerHover(){ObserverView view;ObserverUnits units;return ((uint32_t(__cdecl*)())0x46d590)();}
#if defined(MYTH_OBSERVER_CAMERA_TEST) || defined(MYTH_HUD_TEST)
void dumpObserverFrame(){
 static unsigned rendered=0;++rendered;if(rendered!=60&&rendered!=200&&rendered!=400)return;
 void* surface=mem<void*>(0x65181c);void* palette=nullptr;RGBQUAD colors[256]{};PALETTEENTRY entries[256]{};
 void* primary=mem<void*>(0x115f814);if(primary&&SUCCEEDED(((HRESULT(WINAPI*)(void*,void**))(*(void***)primary)[20])(primary,&palette))&&palette){((HRESULT(WINAPI*)(void*,DWORD,DWORD,DWORD,PALETTEENTRY*))(*(void***)palette)[4])(palette,0,0,256,entries);((ULONG(WINAPI*)(void*))(*(void***)palette)[2])(palette);}
 for(unsigned i=0;i<256;++i){colors[i].rgbRed=entries[i].peRed;colors[i].rgbGreen=entries[i].peGreen;colors[i].rgbBlue=entries[i].peBlue;}
 uint8_t desc[124];if(!lockSurface(surface,desc))return;
 int width=mem<int32_t>(0x115e2fc),height=mem<int32_t>(0x115e300),pitch=mem<int32_t>((uintptr_t)desc+16);auto pixels=mem<uint8_t*>((uintptr_t)desc+36);
 wchar_t name[64];swprintf_s(name,L"\\observer-frame-%u.bmp",rendered);FILE* f=_wfopen((root+name).c_str(),L"wb");if(f){BITMAPFILEHEADER header{};header.bfType=0x4d42;header.bfOffBits=14+40+1024;header.bfSize=header.bfOffBits+width*height;BITMAPINFOHEADER info{};info.biSize=40;info.biWidth=width;info.biHeight=-height;info.biPlanes=1;info.biBitCount=8;info.biSizeImage=width*height;fwrite(&header,14,1,f);fwrite(&info,40,1,f);fwrite(colors,1024,1,f);for(int row=0;row<height;++row)fwrite(pixels+row*pitch,width,1,f);fclose(f);}unlockSurface(surface);
}
#endif
#include "local_ui.h"
uint32_t __cdecl observerHud(){serviceBattleMusic();attachLocalInput();confineCursor();updateWallDrag();logSpell();ObserverView view;
#ifdef MYTH_PERF_TEST
 auto started=counterNow();drawResources();profileRender(1,started);started=counterNow();drawTimer();profileRender(2,started);
#else
 drawQueuedBuildings();drawResources();drawTimer();
#endif
#if defined(MYTH_OBSERVER_CAMERA_TEST) || defined(MYTH_HUD_TEST)
 dumpObserverFrame();
#endif
auto result=((uint32_t(__cdecl*)())0x46c380)();restoreHeroes();restoreTimer();restoreResources();return result;}
// The hero bar is the lowest layer of the interface. The selection stage 46BEA0 first draws the
// unit markers with the surface locked, unlocks it (46C196) and then calls 466520 on B9022C at
// 46C1A1, which writes the chat and message lines through GDI; the panel, the chat input and the
// hero arrival portrait (46C353..46C368) follow. Painting the bar in place of that call, then
// calling 466520, keeps every one of them above it. (It was painted at the last stage at first,
// then before the arrival portrait at 46C353, which still left it over the chat.) The underlay is
// still restored after presentation (observerHud).
bool patch(uintptr_t where,const void* bytes,size_t n);
int __fastcall heroLayer(void* text,void*){heroSurface=nullptr;heroUnderlay.clear();drawHeroes();return ((int(__thiscall*)(void*))0x466520)(text);}
bool installHeroLayer(){
 if(memcmp((void*)0x46c196,"\xe8\x95\x39\x04\x00\x5f\xb9\x2c\x02\xb9\x00\xe8",12)||0x46c1a6+mem<int32_t>(0x46c1a2)!=0x466520)return true;
 uint8_t call[5]={0xe8};mem<int32_t>((uintptr_t)call+1)=(int32_t)((uintptr_t)heroLayer-0x46c1a6);return patch(0x46c1a1,call,5);
}
bool write(const void* p,size_t n){if(failed)return false;if(!output||ftell(output)<0||ftell(output)+n>128u*1024*1024||fwrite(p,1,n,output)!=n){fail("ERROR: replay write failed or size limit reached");return false;}return true;}
bool read(void* p,size_t n){if(cursor>input.size()||n>input.size()-cursor){fail("ERROR: truncated replay");return false;}memcpy(p,input.data()+cursor,n);cursor+=n;return true;}
void finish(){
#ifdef MYTH_PERF_TEST
 profileFinish();
#endif
 if(playback&&musicAvailable)requestMusic(0);
 if(output){uint32_t end=0xffffffff;write(&end,4);fflush(output);fclose(output);output=nullptr;}
 active=false;
#if defined(MYTH_REPLAY_TEST)||defined(MYTH_PERF_TEST)||defined(MYTH_HUD_TEST)
 completed=true;
#else
 // A finished recording does not end recording for this process: the next battle starts a new
 // one (begin -> nextRecording). Until 2026-12-29 only the first battle of a launch was kept,
 // so every later match of a lobby evening had no replay.
 if(playback||failed)completed=true;else{frames=0;frame=Frame{};commands.clear();}
#endif
 if(!failed)status("COMPLETE");
}
int __cdecl savePath(int /*slot*/,char* path){
 if(privateSave){strcpy_s(path,MAX_PATH,checkpoint);return 1;}
 // The original routine is only bypassed during our own save/load operation.
 return 0;
}
uintptr_t pathContinue=0x48d175;
__declspec(naked) void pathHook(){__asm {
 cmp byte ptr [privateSave],0
 je original
 mov eax,[esp+8]
 push eax
 mov eax,[esp+8]
 push eax
 call savePath
 add esp,8
 ret
 original:
 movsx eax,word ptr [esp+4]
 jmp [pathContinue]
}}
bool checkpointOperation(bool load){
 privateSave=true;
 int result=((int(__cdecl*)(int))(load?0x48d6f0:0x48d330))(0);
 privateSave=false;
 return result==1;
}
// The session folder of a following recording: "<root>-<n>" with a copy of the launcher's
// identity.json whose RecordedAt is now. Both launchers publish every finished session they
// find under R\ (Replays.Recover), so nothing else has to know about the new folder.
bool copyIdentity(const std::wstring& to){
 FILE* f=_wfopen((root+L"\\identity.json").c_str(),L"rb");if(!f)return false;
 std::string text;char block[4096];size_t n;while((n=fread(block,1,sizeof(block),f))>0){text.append(block,n);if(text.size()>65536)break;}fclose(f);
 size_t key=text.find("\"RecordedAt\"");if(key==std::string::npos||text.size()>65536)return false;
 size_t colon=text.find(':',key+12);if(colon==std::string::npos)return false;
 size_t first=text.find_first_not_of(" \t\r\n",colon+1);if(first==std::string::npos||text[first]!='"')return false;
 size_t last=text.find('"',first+1);if(last==std::string::npos)return false;
 SYSTEMTIME t;GetSystemTime(&t);char now[40];
 sprintf_s(now,"%04u-%02u-%02uT%02u:%02u:%02u.%03u0000Z",t.wYear,t.wMonth,t.wDay,t.wHour,t.wMinute,t.wSecond,t.wMilliseconds);
 text.replace(first+1,last-first-1,now);
 f=_wfopen((to+L"\\identity.json").c_str(),L"wb");if(!f)return false;
 bool ok=fwrite(text.data(),1,text.size(),f)==text.size();return fclose(f)==0&&ok;
}
bool nextRecording(){
 std::wstring next=root+L"-"+std::to_wstring(recordings+1);
 char path[MAX_PATH];BOOL replaced=FALSE;
 if(!WideCharToMultiByte(CP_ACP,WC_NO_BEST_FIT_CHARS,(next+L"\\initial.dat").c_str(),-1,path,MAX_PATH,nullptr,&replaced)||replaced||strlen(path)>=120)return false;
 if(!CreateDirectoryW(next.c_str(),nullptr)||!copyIdentity(next))return false;
 strcpy_s(checkpoint,path);
 EnterCriticalSection(&statusLock);recordRoot=next;statusFinal=false;pendingProgress[0]=0;LeaveCriticalSection(&statusLock);
 return true;
}
void begin(){
 if(active||failed)return;
 // No folder for a following recording (no identity.json = the launcher is not recording, or
 // the folder cannot be made): keep what was recorded and stop, as before.
 if(!playback&&recordings&&!nextRecording()){completed=true;return;}
 if(playback){
  // Start a local battle first so native resources and DirectDraw surfaces exist.
  // The native full loader restores the recorded map, player slots and objects.
  if(!checkpointOperation(true)){fail("ERROR: initial save restore failed");return;}
  // Save files include the recorder's minimap origin. Rebind local UI after
  // loading so a wide-screen checkpoint cannot draw beyond a smaller surface.
  ((void(__thiscall*)(void*))0x49de70)((void*)0x7a2ce8);
  restoreNames();
 }else{
  // Saving emits a UI notification packet. Preserve the queue around that call.
  uint8_t queue[0x34c];memcpy(queue,(void*)(0xa6e9a8+0x6cc),sizeof(queue));
  State before=snapshot();
  bool ok=checkpointOperation(false);
  memcpy((void*)(0xa6e9a8+0x6cc),queue,sizeof(queue));
  if(!ok||!equal(before,snapshot())){fail("ERROR: initial save changed simulation state");return;}
  std::wstring path=recordDir()+L"\\commands.partial";
  output=_wfopen(path.c_str(),L"wb");if(!output){fail("ERROR: cannot create recording");return;}
  setvbuf(output,nullptr,_IOFBF,1024*1024);
  write("MYTHRP01",8);
  saveNames();++recordings;
 }
 active=true;status(playback?"PLAYING":"RECORDING");
 if(playback){FILE* f=_wfopen((root+L"\\timing.txt").c_str(),L"rb");if(f){unsigned n=0;if(fscanf(f,"%u",&n)==1&&n>=10&&n<=1000)tickMilliseconds=n;fclose(f);}}
 else {
  tickMilliseconds=((uint32_t(__cdecl*)())0x466960)();
  FILE* f=_wfopen((recordDir()+L"\\timing.txt").c_str(),L"wb");if(f){fprintf(f,"%u",tickMilliseconds);fclose(f);}
 }
 LARGE_INTEGER frequency;QueryPerformanceFrequency(&frequency);clockFrequency=frequency.QuadPart;playbackClock=counterNow();
}
void __cdecl capture(const Packet* packet,uint32_t player){
 if(!inside||failed||playback)return;
 if(player>=8||commands.size()>=400){fail("ERROR: invalid command batch");return;}
 Command c{player,*packet};commands.push_back(c);
}
uintptr_t packetContinue=0x4353a7;
__declspec(naked) void packetHook(){__asm {
 pushfd
 pushad
 mov eax,[esp+36+0x18]
 push eax
 push ebp
 call capture
 add esp,8
 popad
 popfd
 movsx ecx,ax
 lea ecx,[ecx+ecx*2]
 jmp [packetContinue]
}}
void __cdecl prepareCommands(){
 dispatchEntered=true;
#ifdef MYTH_REPLAY_TEST
 // Test build only: exercise the real consumed-command path for every slot.
 static bool fixtureSent=false;
 if(!playback&&inside&&!fixtureSent&&mem<uint32_t>(0xa6ea50)>=10){
  fixtureSent=true;
  for(unsigned player=0;player<8;++player){
   auto p=(Packet*)(0xa6f280+player*50*104);memset(p,0,sizeof(*p));
   mem<uint16_t>((uintptr_t)p)=65;mem<uint16_t>((uintptr_t)p+12)=(uint16_t)player;
   mem<uint32_t>((uintptr_t)p+16)=mem<uint32_t>(0xa6ea50)-1;
  }
 }
#endif
 if(!playback||!inside||failed)return;
 // Playback is offline: replace all eight player queues, including remote slots.
 memset((void*)0xa6f280,0,8*50*104);
 unsigned used[8]{};
 for(auto& c:commands){
  uint16_t kind=mem<uint16_t>((uintptr_t)c.packet.bytes),count=mem<uint16_t>((uintptr_t)c.packet.bytes+20);
  if(c.player>=8||used[c.player]>=50||kind<1||kind>363||count>20){fail("ERROR: invalid player queue");return;}
  for(unsigned i=0;i<count;++i){auto id=mem<uint16_t>((uintptr_t)c.packet.bytes+22+4*i);if(id<1||id>1199){fail("ERROR: invalid unit handle");return;}}
  auto target=(Packet*)(0xa6f280+(c.player*50+used[c.player]++)*104);
  *target=c.packet;
  // Offline native dispatch uses a one-tick latency instead of network latency.
  memcpy(target->bytes+16,&frame.before.tick,4);
  mem<uint32_t>((uintptr_t)target+16)--;
 }
}
uintptr_t queueContinue=0x43535d;
__declspec(naked) void queueHook(){__asm {
 pushfd
 pushad
 call prepareCommands
 popad
 popfd
 xor edi,edi
 mov esi,0xb1656e
 jmp [queueContinue]
}}
uint32_t __cdecl dispatch(){
 uint32_t result=((uint32_t(__cdecl*)())0x4352d0)();
 if(playback&&inside)return dispatchResult;
 dispatchResult=result;return result;
}
uint32_t __cdecl timerGate(){
 uint32_t result=((uint32_t(__cdecl*)())0x46c7a0)();
 // Wall-clock latency is not part of deterministic simulation. Reproduce the
 // recorded gate outcome, including command-only attempts without a tick.
 return playback&&inside?(frame.after.tick>frame.before.tick?1:0):result;
}
void __cdecl disableLiveCommands(){ }
bool pauseRequested(){
 DWORD foregroundPid=0;GetWindowThreadProcessId(GetForegroundWindow(),&foregroundPid);
 uint32_t down=0;
 if(foregroundPid==GetCurrentProcessId()&&!mem<uint32_t>(0xb9022c)){
  if((GetAsyncKeyState('1')|GetAsyncKeyState(VK_NUMPAD1))&0x8000)down|=1;
  if((GetAsyncKeyState('2')|GetAsyncKeyState(VK_NUMPAD2))&0x8000)down|=2;
  if((GetAsyncKeyState('4')|GetAsyncKeyState(VK_NUMPAD4))&0x8000)down|=4;
 }
 uint32_t previous=speed;setSpeedKeys(down);
 if(speed!=previous)writeSpeed();
 if(GetTickCount()-lastControl>=100){
  lastControl=GetTickCount();
  FILE* f=_wfopen((root+L"\\control.txt").c_str(),L"rb");
  if(f){char text[16]{};fread(text,1,15,f);fclose(f);
   if(!strcmp(text,"pause"))paused=true;
   if(!strcmp(text,"play"))paused=false;
   if(!strcmp(text,"speed1")||!strcmp(text,"speed1.5"))speed=150;
   if(!strcmp(text,"speed2"))speed=200;
   if(!strcmp(text,"speed4"))speed=400;
   if(!strcmp(text,"step")){paused=false;stepping=true;FILE* w=_wfopen((root+L"\\control.txt").c_str(),L"wb");if(w){fwrite("pause",1,5,w);fclose(w);}}
  }
 }
 return paused;
}
uint32_t __cdecl advanceHook(){
#ifdef MYTH_PERF_TEST
 if(completed){Sleep(10);return 0;}
#endif
 if(completed)return playback?0:((uint32_t(__cdecl*)())advance)();
 if(failed)return playback?0:((uint32_t(__cdecl*)())advance)();
 if(playback&&pauseRequested()){playbackClock=counterNow();return 0;}
 if(!active)begin();
 if(failed)return playback?0:((uint32_t(__cdecl*)())advance)();
 if(!playback&&frames&&mem<uint32_t>(0xa6ea50)<frame.after.tick){finish();return ((uint32_t(__cdecl*)())advance)();}
 commands.clear();size_t frameStart=cursor;
 if(playback){
  uint32_t tag=0;if(!read(&tag,4))return 0;
  if(tag==0xffffffff){finish();completed=true;return 0;}
  if(tag!=1||!read(&frame,sizeof(frame))||frame.count>400){fail("ERROR: invalid replay frame");return 0;}
  commands.resize(frame.count);
  if(!read(commands.data(),commands.size()*sizeof(Command)))return 0;
  if(!equal(snapshot(),frame.before)){fail("ERROR: replay state mismatch before frame");return 0;}
  dispatchResult=frame.result;
  if(frame.after.tick>frame.before.tick&&!stepping&&counterNow()-playbackClock<framePeriod()){cursor=frameStart;return 0;}
 }else {frame={};frame.before=snapshot();dispatchResult=1;}
 inside=true;dispatchEntered=false;
 uint32_t result=((uint32_t(__cdecl*)())advance)();
 inside=false;
 State after=snapshot();
#ifdef MYTH_SYNC_TEST
 // Test-only trace: stable state, native unit accumulator, and the frame RNG
 // used by the network verifier (48760B sends A6EA60 & 15).
 static FILE* syncTrace=nullptr;
 if(!syncTrace)syncTrace=_wfopen((root+L"\\sync-trace.txt").c_str(),L"wb");
 if(syncTrace&&(dispatchEntered||!equal(after,frame.before)||equal(frame.before,frame.after))){fprintf(syncTrace,"%u %u %u %08x %08x %08x\n",frames,after.tick,after.seed,after.hash,mem<uint32_t>(0xb2e9a8),mem<uint32_t>(0xa6ea60));fflush(syncTrace);}
#endif
 if(playback){
  // The native input/timer gate can return before simulation starts. Such calls
  // are not frames and must not consume the next recorded simulation frame.
  if(!dispatchEntered&&equal(after,frame.before)&&!equal(frame.before,frame.after)){cursor=frameStart;return result;}
  if(!equal(after,frame.after)){
   char detail[256];sprintf_s(detail,"ERROR: frame %u expected %u/%u/%u/%08x actual %u/%u/%u/%08x",frames,frame.after.tick,frame.after.seed,frame.after.units,frame.after.hash,after.tick,after.seed,after.units,after.hash);fail(detail);
  }
 }
 else if(!equal(frame.before,after)||!commands.empty()) {
  frame.after=after;frame.result=dispatchResult;frame.count=(uint32_t)commands.size();
  uint32_t tag=1;write(&tag,4);write(&frame,sizeof(frame));write(commands.data(),commands.size()*sizeof(Command));
 }else return result;
 ++frames;if(playback&&stepping){paused=true;stepping=false;}
 if(playback&&after.tick>frame.before.tick){playbackClock+=framePeriod();int64_t now=counterNow();if(now-playbackClock>framePeriod()*2)playbackClock=now;}
 if(output&&frames%300==0)fflush(output);
 if(frames%100==0){char text[80];sprintf_s(text,"%s %u %u",playback?"PLAYING":"RECORDING",frames,after.tick);progressStatus(text);}
#ifdef MYTH_PERF_TEST
 if(!playback&&frames>=1000)finish();
#endif
 return result;
}
namespace teamcolor{void tick();}
void __cdecl bootstrap(){
 teamcolor::tick();
 uint16_t state=mem<uint16_t>(0x4dec90);
#ifdef MYTH_HUD_TEST
 if(hudOnly&&(state==9||state==220)){
  ((void(__cdecl*)())0x41f980)();((void(__cdecl*)())0x46afd0)();
  if(!checkpointOperation(true)){fail("ERROR: HUD fixture restore failed");return;}
  ((void(__cdecl*)(int))0x468b20)(mem<int16_t>(0xca5628));((int(__cdecl*)(int))0x469a40)(mem<uint8_t>(0xb137bc));mem<uint16_t>(0x4dec90)=3;return;
 }
#endif
 if(!playback&&active&&state!=3&&state!=22&&state!=23){finish();return;}
 if(playback&&active&&state!=3&&state!=22&&state!=23){
  if(cursor+4==input.size()&&mem<uint32_t>((uintptr_t)input.data()+cursor)==0xffffffff){cursor+=4;finish();}
  else fail("ERROR: replay left battle before its final record");
  return;
 }
 if(active||failed||completed)return;
#ifdef MYTH_REPLAY_TEST
 bool fromSave=!playback&&GetFileAttributesW((root+L"\\initial.dat").c_str())!=INVALID_FILE_ATTRIBUTES;
 if(!playback&&!fromSave)return;
#else
 if(!playback)return;
#endif
 // Run on the native game thread once the initial menus have been initialized.
 // Follow the native LOAD return path: full loader, battle graphics, state 3.
 if(state!=9&&state!=220)return;
#ifdef MYTH_REPLAY_TEST
 if(fromSave){
#ifndef MYTH_PERF_TEST
  if(!checkpointOperation(true)){fail("ERROR: fixture restore failed");return;}
#endif
 }
#endif
 // The renderer must be in battle mode BEFORE loading the checkpoint palette.
 // Recreating DirectDraw surfaces afterwards discarded that palette (black
 // screen), and bypassing the menu exit left menumusic.YAV playing.
 if(playback)((void(__cdecl*)())0x41f980)();
 ((void(__cdecl*)())0x46afd0)();
#ifdef MYTH_PERF_TEST
 if(fromSave){((void(__cdecl*)())0x41f980)();if(!checkpointOperation(true)){fail("ERROR: perf fixture restore failed");return;}((void(__thiscall*)(void*))0x49de70)((void*)0x7a2ce8);}
#endif
 if(playback){
  begin();if(failed)return;
  HWND window=mem<HWND>(0x7a2ce0);
  previousWindowProc=(WNDPROC)SetWindowLongPtrA(window,GWLP_WNDPROC,(LONG_PTR)replayWindowProc);
  if(!previousWindowProc){fail("ERROR: replay keyboard hookup failed");return;}
  ((void(__cdecl*)(int))0x468b20)(mem<int16_t>(0xca5628));
  int player=mem<int32_t>(0xcbdc3c);
  if(player<0||player>=8){fail("ERROR: invalid viewpoint player");return;}
  ((int(__cdecl*)(int))0x469a40)(mem<uint8_t>(0xb137bc+player*0x33d4));
 }
 mem<uint16_t>(0x4dec90)=3;
 mem<uint32_t>(0xcedd74)=0;mem<uint32_t>(0xcedd78)=0;
 mem<uint32_t>(0xcedd7c)=0;mem<uint32_t>(0xcedd80)=0;
#ifdef MYTH_REPLAY_TEST
 if(fromSave)begin();
#endif
}
uintptr_t loopContinue=0x470cd8;
__declspec(naked) void loopHook(){__asm {
 pushfd
 pushad
 call bootstrap
 popad
 popfd
 movsx eax,word ptr ds:[0x4dec90]
 jmp [loopContinue]
}}
bool patch(uintptr_t where,const void* bytes,size_t n){
 DWORD old;if(!VirtualProtect((void*)where,n,PAGE_EXECUTE_READWRITE,&old))return false;
 edits.push_back({where,std::vector<uint8_t>((uint8_t*)where,(uint8_t*)where+n)});
 memcpy((void*)where,bytes,n);FlushInstructionCache(GetCurrentProcess(),(void*)where,n);
 DWORD ignored;VirtualProtect((void*)where,n,old,&ignored);return true;
}
void rollback(){
 for(auto e=edits.rbegin();e!=edits.rend();++e){DWORD old;if(VirtualProtect((void*)e->where,e->before.size(),PAGE_EXECUTE_READWRITE,&old)){memcpy((void*)e->where,e->before.data(),e->before.size());FlushInstructionCache(GetCurrentProcess(),(void*)e->where,e->before.size());DWORD ignored;VirtualProtect((void*)e->where,e->before.size(),old,&ignored);}}
 edits.clear();
}
bool jump(uintptr_t where,void* target,size_t length){
 uint8_t b[16];if(length<5||length>sizeof(b))return false;
 memset(b,0x90,length);b[0]=0xe9;mem<int32_t>((uintptr_t)b+1)=(int32_t)((uintptr_t)target-where-5);
 return patch(where,b,length);
}
#include "online.h"
#include "button_keys.h"
#include "hud_cancel.h"
#include "menu_fixes.h"
#include "team_colors.h"
// Without a recording there is no loopHook; the colours of a room still have to be put back
// after its battle.
void __cdecl colorTick(){teamcolor::tick();}
__declspec(naked) void colorLoopHook(){__asm {
 pushfd
 pushad
 call colorTick
 popad
 popfd
 movsx eax,word ptr ds:[0x4dec90]
 jmp [loopContinue]
}}
bool install(){
 wchar_t dir[32768],mode[16];
 if(!GetEnvironmentVariableW(L"MYTH_REPLAY_DIR",dir,32768))return true;
 root=dir;GetEnvironmentVariableW(L"MYTH_REPLAY_MODE",mode,16);loadKeyMap();playback=!wcscmp(mode,L"play");hudOnly=!wcscmp(mode,L"hud");
 // The native CRT uses ANSI file names. A launcher-created short ASCII staging
 // directory is required; never silently replace an unrepresentable path.
 BOOL replaced=FALSE;
 if(!WideCharToMultiByte(CP_ACP,WC_NO_BEST_FIT_CHARS,(root+L"\\initial.dat").c_str(),-1,checkpoint,MAX_PATH,nullptr,&replaced)||replaced||strlen(checkpoint)>=120)return false;
 wchar_t gamePath[32768];DWORD gameLength=GetModuleFileNameW(nullptr,gamePath,32768);
 if(gameLength&&gameLength<32768){battleMusicPath=gamePath;size_t slash=battleMusicPath.find_last_of(L"\\/");
  if(slash!=std::wstring::npos){battleMusicPath.resize(slash);battleMusicPath+=L"\\BGM\\Track02.mp3";
   musicAvailable=GetFileAttributesW(battleMusicPath.c_str())!=INVALID_FILE_ATTRIBUTES;
  }
 }
 if(musicAvailable){
  // Validate every CD entry before installing any replacement.
  if(memcmp((void*)0x45bbb0,"\xa1\xa0\x54\x6c\x00",5)||memcmp((void*)0x45bc80,"\xa1\xa0\x54\x6c\x00",5)||memcmp((void*)0x45bcd0,"\x51\xa1\xa0\x54\x6c\x00",6)||memcmp((void*)0x45bdb0,"\x83\xec\x10\x8b\x15",5))return false;
  if(!jump(0x45bbb0,(void*)fileMusicPlay,5)||!jump(0x45bc80,(void*)fileMusicStop,5)||!jump(0x45bcd0,(void*)fileMusicPause,6)||!jump(0x45bdb0,(void*)fileMusicTrack,9))return false;
 }
 installOnline();
 if(!playback)installButtonKeys();
 installHudCancel();
 installMenuFixes();
 if(!playback)installTeamColors();
 if(hudOnly){
#ifndef MYTH_HUD_TEST
  if(!memcmp((void*)0x470cd1,"\x0f\xbf\x05\x90\xec\x4d\x00",7))jump(0x470cd1,(void*)colorLoopHook,7);
#endif
  if(mem<uint8_t>(0x471fa8)!=0xe8||0x471fad+mem<int32_t>(0x471fa9)!=0x46c380)return false;
  uint8_t call[5]={0xe8};mem<int32_t>((uintptr_t)call+1)=(int32_t)((uintptr_t)observerHud-0x471fad);if(!patch(0x471fa8,call,5))return false;
  if(!installHeroLayer())return false;
#ifdef MYTH_HUD_TEST
  if(!jump(0x470cd1,(void*)loopHook,7)||!jump(0x48d170,(void*)pathHook,5))return false;
#endif
  status("HUD_READY");return true;
 }
 if(playback){
  FILE* f=_wfopen((root+L"\\commands.bin").c_str(),L"rb");if(!f)return false;
  fseek(f,0,SEEK_END);long n=ftell(f);rewind(f);
  if(n<12||n>128*1024*1024){fclose(f);return false;}
  input.resize(n);bool ok=fread(input.data(),1,n,f)==(size_t)n;fclose(f);
  if(!ok||memcmp(input.data(),"MYTHRP01",8))return false;
 }
 // Reject any unexpected baseline, before changing a single byte.
 if(memcmp((void*)0x46c5a0,"\x83\xec\x08\xe8\x98\xa1\xff\xff",8)||
    memcmp((void*)0x4353a1,"\x0f\xbf\xc8\x8d\x0c\x49",6)||
    memcmp((void*)0x435356,"\x33\xff\xbe\x6e\x65\xb1\x00",7)||
    memcmp((void*)0x48d170,"\x0f\xbf\x44\x24\x04",5)||
    memcmp((void*)0x470cd1,"\x0f\xbf\x05\x90\xec\x4d\x00",7)||
    memcmp((void*)0x46c69c,"\xe8\x2f\x8c\xfc\xff",5)||
    memcmp((void*)0x46c6a9,"\xe8\xf2\x00\x00\x00",5))return false;
 uintptr_t commandTarget=0x435045+mem<int32_t>(0x435041);
 if(playback)for(auto call: {std::pair<uintptr_t,uintptr_t>{0x46be1a,0x480850},{0x480c84,0x4069b0},{0x480dba,0x4069b0},{0x46c68d,0x47fa10},{0x471f02,0x46bda0},{0x471f62,0x46be00},{0x471f85,0x46bea0},{0x471fa8,0x46c380}})
  if(mem<uint8_t>(call.first)!=0xe8||call.first+5+mem<int32_t>(call.first+1)!=call.second)return false;
 bool hdCommand=mem<uint8_t>(0x435040)==0xe9&&mem<uint8_t>(0x435045)==0x90&&commandTarget>=0x11d0000&&commandTarget<0x11d2000;
 if(memcmp((void*)0x435040,"\x81\xec\xb8\x00\x00\x00",6)&&!hdCommand)return false;
 advance=VirtualAlloc(nullptr,32,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE);
 if(!advance)return false;
 auto t=(uint8_t*)advance;memcpy(t,(void*)0x46c5a0,8);
 mem<int32_t>((uintptr_t)t+4)=(int32_t)(0x466740-(uintptr_t)t-8);
 jump((uintptr_t)t+8,(void*)0x46c5a8,5);
 uint8_t call[5]={0xe8};mem<int32_t>((uintptr_t)call+1)=(int32_t)((uintptr_t)dispatch-0x46c6a1);
 uint8_t timer[5]={0xe8};mem<int32_t>((uintptr_t)timer+1)=(int32_t)((uintptr_t)timerGate-0x46c6ae);
 if(playback&&!patch(0x435040,"\xb8\x01\x00\x00\x00\xc3",6))return false;
 if(playback){
  if(memcmp((void*)0x433560,"\x66\x8b\x15\xa6\x72\x66\x00",7)||memcmp((void*)0x41fb50,"\x81\xec\xb0\x00\x00\x00",6)||memcmp((void*)0x431330,"\x81\xec\x88\x00\x00\x00",6))return false;
  // The HD terrain traversal was widened, but the separate ground-unit pass
  // retained the original +/-13 tiles. Match the enlarged terrain traversal.
  // Recipes from 0.7.2 on already carry 24; older replay recipes still have 13.
  // The loop-continuation bounds (48104D/48106A) belong to the same traversal.
  for(uintptr_t address:{0x480c9c,0x480cad,0x480cc5,0x480cc9,0x48104d,0x48106a}){
   uint8_t now=mem<uint8_t>(address);if(now==24)continue;
   if(now!=13)return false;uint8_t radius=24;if(!patch(address,&radius,1))return false;
  }
  // Each site is a fog query whose branch bypasses only a positional sound.
  for(uintptr_t site:soundVisibilitySites){if(mem<uint8_t>(site)!=0xe8||site+5+mem<int32_t>(site+1)!=0x42bc80)return false;uint8_t soundCall[5]={0xe8};mem<int32_t>((uintptr_t)soundCall+1)=(int32_t)((uintptr_t)observerSoundVisible-site-5);if(!patch(site,soundCall,5))return false;}
  if(memcmp((void*)0x4905d0,"\x8b\x44\x24\x04\x8b\xc8",6)||!jump(0x4905d0,(void*)observerEffectDraw,6))return false;
  if(mem<uint8_t>(0x433622)!=17||mem<uint8_t>(0x433637)!=17)return false;uint8_t radius=24;if(!patch(0x433622,&radius,1)||!patch(0x433637,&radius,1))return false;
  if(mem<uint8_t>(0x431ca4)!=0xe8||0x431ca9+mem<int32_t>(0x431ca5)!=0x4b8800)return false;
  uint8_t wave[5]={0xe8};mem<int32_t>((uintptr_t)wave+1)=(int32_t)((uintptr_t)observerWavePlay-0x431ca9);if(!patch(0x431ca4,wave,5))return false;
  // Filter the shared sound queue instead of disabling every effect sound.
  if(!jump(0x433560,(void*)observerSoundQueue,7)||!patch(0x41fb50,"\xb8\x01\x00\x00\x00\xc3",6)||!patch(0x431330,"\xb8\x01\x00\x00\x00\xc3",6))return false;
 }
 if(playback){
  for(auto site: {std::pair<uintptr_t,uintptr_t>{0x46be1a,(uintptr_t)observerMapUnits},{0x480c84,(uintptr_t)observerUnitSprite},{0x480dba,(uintptr_t)observerUnitSprite},{0x46c68d,(uintptr_t)observerFog},{0x471f02,(uintptr_t)observerBackground},{0x471f62,(uintptr_t)observerUnits},{0x471f85,(uintptr_t)observerSelection},{0x471fa8,(uintptr_t)observerHud}}){
   uint8_t code[5]={0xe8};mem<int32_t>((uintptr_t)code+1)=(int32_t)(site.second-site.first-5);if(!patch(site.first,code,5))return false;
  }
 }
 // Optional: older replay recipes may have changed this call; then hovering keeps the native rule.
 if(playback&&mem<uint8_t>(0x46e3e0)==0xe8&&0x46e3e5+mem<int32_t>(0x46e3e1)==0x46d590){
  uint8_t code[5]={0xe8};mem<int32_t>((uintptr_t)code+1)=(int32_t)((uintptr_t)observerHover-0x46e3e5);if(!patch(0x46e3e0,code,5))return false;
 }
 // Hero arrival/departure announcements (portrait, name and voice through
 // 00453280) are shown only for the local player's heroes: production at
 // 0045E8ED and loss at 0040E559 branch away when the owner (+76) is not
 // [CBDC3C]. In a live match every PC already runs them for its own heroes
 // only, so they are client-local UI. In playback show them for every
 // player. Optional: an unexpected executable keeps the native rule.
 if(playback){
  if(!memcmp((void*)0x45e8e2,"\xa1\x3c\xdc\xcb\x00\x0f\xbe\x4e\x76\x3b\xc8\x75\x5a",13)&&!patch(0x45e8ed,"\x90\x90",2))return false;
  if(!memcmp((void*)0x40e54f,"\x0f\xbe\x46\x76\x3b\x05\x3c\xdc\xcb\x00\x0f\x85\x92\x00\x00\x00",16)&&!patch(0x40e559,"\x90\x90\x90\x90\x90\x90",6))return false;
 }
 // Selected-unit panel. With one unit selected the selection stage draws its panel through
 // 00424760 -> 00407A70 (the only callers: 0046C303, 00424799). Three of the panel's parts first
 // compare the unit's owner (+76) with [CBDC3C] and draw nothing for anyone else: the building's
 // work in progress (00407D30: the unit, research or upgrade being made, its gauge and its name
 // 00407D6C), the units it carries (00408340, 0040836C) and the animated building part (00407AF0,
 // 00407B01). A replay therefore showed production and research only in the recorder's buildings.
 // In playback draw them for every owner. They read the unit and draw; a live match already runs
 // them on one PC only. Optional: other bytes keep the native rule.
 if(playback){
  const char* nop6="\x90\x90\x90\x90\x90\x90";
  if(!memcmp((void*)0x407d66,"\x0f\xbe\x53\x76\x3b\xd1\x0f\x85\xc7\x02\x00\x00",12)&&!patch(0x407d6c,nop6,6))return false;
  if(!memcmp((void*)0x408366,"\x0f\xbe\x57\x76\x3b\xd1\x0f\x85\x33\x01\x00\x00",12)&&!patch(0x40836c,nop6,6))return false;
  if(!memcmp((void*)0x407af0,"\x0f\xbe\x51\x76\xa1\x3c\xdc\xcb\x00",9)&&!memcmp((void*)0x407aff,"\x3b\xd0\x0f\x85\xf0\x00\x00\x00",8)&&!patch(0x407b01,nop6,6))return false;
 }
 if(!playback){if(mem<uint8_t>(0x471fa8)!=0xe8||0x471fad+mem<int32_t>(0x471fa9)!=0x46c380)return false;uint8_t hud[5]={0xe8};mem<int32_t>((uintptr_t)hud+1)=(int32_t)((uintptr_t)observerHud-0x471fad);if(!patch(0x471fa8,hud,5)||!installHeroLayer())return false;}
#ifdef MYTH_PERF_TEST
 if(!playback)for(auto site:{std::pair<uintptr_t,uintptr_t>{0x46c68d,(uintptr_t)observerFog},{0x471f02,(uintptr_t)observerBackground}}){uint8_t code[5]={0xe8};mem<int32_t>((uintptr_t)code+1)=(int32_t)(site.second-site.first-5);if(!patch(site.first,code,5))return false;}
 // Keep benchmark commands/camera independent of physical desktop input.
 if(!playback&&(!patch(0x435040,"\xb8\x01\x00\x00\x00\xc3",6)||!patch(0x46ce00,"\xc3",1)))return false;
#endif
 if(!jump(0x470cd1,(void*)loopHook,7)||!patch(0x46c6a9,timer,5)||!patch(0x46c69c,call,5)||!jump(0x48d170,(void*)pathHook,5)||
    !jump(0x4353a1,(void*)packetHook,6)||!jump(0x435356,(void*)queueHook,7)||!jump(0x46c5a0,(void*)advanceHook,8))return false;
 status("READY");return true;
}
}
BOOL WINAPI DllMain(HINSTANCE module,DWORD reason,LPVOID){
 if(reason==DLL_PROCESS_ATTACH){DisableThreadLibraryCalls(module);if(!install()){rollback();return FALSE;}}
 if(reason==DLL_PROCESS_DETACH){releaseCursor();if(output)finish();}
 return TRUE;
}
