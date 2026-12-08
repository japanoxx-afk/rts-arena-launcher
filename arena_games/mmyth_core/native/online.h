// Online play on the community server (included by replay.cpp; record and HUD modes only).
// Everything here is applied in memory after the game has started, so the
// executable on disk — and with it every replay's patch hash — stays the same.
//
//  1. Lobby address. "인터넷 대전" connects to hqteam.hqteam.net:6112, which
//     no longer exists. Point the lobby name (4E1DF8, 20 bytes), both fallback
//     IPs (4E1E0C, 4E1EBC) and the two htons(6112) arguments (49E435 lobby,
//     49F218 chat) at the server; the chat name slot is only 16 bytes, so its
//     push (49F9B9) is redirected to the lobby name.
//  2. Input boxes. Name, password and chat are real Win32 "Edit" child windows
//     which the game places with MoveWindow every frame (4A4EC0) in game
//     coordinates. Under cnc-ddraw the renderer paints over them (the game
//     window has no WS_CLIPCHILDREN) and a scaled window leaves them at the
//     unscaled position. Give the window WS_CLIPCHILDREN and place the boxes by
//     real client size / game resolution, with a matching font.
//  3. DirectPlay relay (mmp2p.c): every player needs incoming TCP/UDP
//     connections, so players behind routers could neither host nor join.
//  4. Command delay. Multiplayer is lockstep with 50 ms turns. At game start
//     the host takes the worst average ping of the room (4858B0), rounds it
//     to milliseconds with max(100, ping) / 100 * 100 + 100, and sends that
//     to everybody (message 0x101); each player then waits ms / 50 + 1 turns,
//     at least 4 (486580). The 100 ms floor means every game below 100 ms
//     ping got 200 ms -> 5 turns (250 ms from click to action) although the
//     game's own minimum is 4 turns. Dropping the floor (mov edx,100 -> 0)
//     gives 100 ms -> 4 turns below 100 ms ping and changes nothing above it.
//     Only the host's value counts and the 4-turn minimum is the same in
//     every copy, so players with an unchanged game stay in step.
//
// Each part checks the bytes it replaces and is skipped, not fatal, on a mismatch.
char onlineText[3][64];
bool onlineSlot(uintptr_t where,size_t size,const char* expected){
 size_t n=strlen(expected);if(n>=size||memcmp((void*)where,expected,n))return false;
 for(size_t i=n;i<size;++i)if(mem<uint8_t>(where+i))return false;return true;
}
bool onlineClean(const char* value,size_t limit){
 size_t n=strlen(value);if(!n||n>=limit)return false;
 for(size_t i=0;i<n;++i){char c=value[i];if(!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='.'||c=='-'))return false;}return true;
}
bool onlineAddress(){
 char* host=onlineText[0];char* ip=onlineText[1];char* portText=onlineText[2];
 if(!GetEnvironmentVariableA("MYTH_HQNET_HOST",host,64)||!GetEnvironmentVariableA("MYTH_HQNET_IP",ip,64)||!GetEnvironmentVariableA("MYTH_HQNET_PORT",portText,64))return false;
 unsigned port=(unsigned)atoi(portText);
 if(!onlineClean(host,20)||!onlineClean(ip,16)||port<1||port>65535)return false;
 if(!onlineSlot(0x4e1df8,20,"hqteam.hqteam.net")||!onlineSlot(0x4e1e0c,16,"211.233.83.20")||!onlineSlot(0x4e1ebc,16,"211.233.83.21")||!onlineSlot(0x4e1ecc,16,"chat.hqteam.net"))return false;
 if(mem<uint32_t>(0x49f9b9)!=0x4e1ecc||mem<uint32_t>(0x49e3ad)!=0x4e1df8)return false;
 for(uintptr_t site:{0x49e435,0x49f218})if(mem<uint8_t>(site)!=0x68||mem<uint32_t>(site+1)!=6112||mem<uint8_t>(site+5)!=0x89)return false;
 char name[20]{},address[16]{};strcpy_s(name,host);strcpy_s(address,ip);uint32_t lobby=0x4e1df8,value=port;
 return patch(0x4e1df8,name,20)&&patch(0x4e1e0c,address,16)&&patch(0x4e1ebc,address,16)&&patch(0x49f9b9,&lobby,4)&&patch(0x49e435+1,&value,4)&&patch(0x49f218+1,&value,4);
}
// cnc-ddraw replaces user32 imports of every module (and GetProcAddress) with
// versions that ignore a style change of the game window, so read the export
// table directly. Its GetWindowInfo is never replaced.
void* onlineExport(HMODULE module,const char* wanted){
 if(!module)return nullptr;auto base=(uintptr_t)module;
 auto nt=base+mem<int32_t>(base+0x3c);auto directory=mem<uint32_t>(nt+0x78);if(!directory)return nullptr;
 auto exports=(IMAGE_EXPORT_DIRECTORY*)(base+directory);
 auto names=(uint32_t*)(base+exports->AddressOfNames);auto ordinals=(uint16_t*)(base+exports->AddressOfNameOrdinals);auto functions=(uint32_t*)(base+exports->AddressOfFunctions);
 for(uint32_t i=0;i<exports->NumberOfNames;++i)if(!strcmp((const char*)(base+names[i]),wanted))return (void*)(base+functions[ordinals[i]]);
 return nullptr;
}
struct OnlineEdit {HWND edit;HFONT font;int key;};
std::vector<OnlineEdit> onlineEdits;
int onlineLetterbox=-1,onlineInteger=0;
// The scaled picture: stretched over the client area, or letterboxed/integer scaled by cnc-ddraw (maintas/boxing).
void onlineViewport(int cw,int ch,int gw,int gh,int& vx,int& vy,int& vw,int& vh){
 vw=cw;vh=ch;
 if(onlineInteger){for(int i=20;i>0;--i)if(gw*i<=cw&&gh*i<=ch){vw=gw*i;vh=gh*i;break;}}
 else if(onlineLetterbox>0){if(cw*gh<=ch*gw)vh=cw*gh/gw;else vw=ch*gw/gh;}
 vx=(cw-vw)/2;vy=(ch-vh)/2;
}
bool onlineSetting(const char* file,const char* key){char v[8]{};GetPrivateProfileStringA("ddraw",key,"",v,sizeof(v),file);char c=(char)(v[0]|0x20);return c=='t'||c=='y'||v[0]=='1';}
void onlineFont(HWND edit,HFONT original,int key,int vw,int gw,int vh,int gh){
 OnlineEdit* entry=nullptr;for(auto& e:onlineEdits)if(e.edit==edit)entry=&e;
 if(!entry){if(!key)return;onlineEdits.push_back({edit,nullptr,0});entry=&onlineEdits.back();}
 if(entry->key==key)return;
 HFONT made=nullptr;LOGFONTA lf;
 if(key&&GetObjectA(original,sizeof(lf),&lf)==sizeof(lf)){lf.lfHeight=lf.lfHeight*vh/gh;lf.lfWidth=lf.lfWidth*vw/gw;made=CreateFontIndirectA(&lf);}
 SendMessageA(edit,WM_SETFONT,(WPARAM)(made?made:original),1);
 if(entry->font)DeleteObject(entry->font);entry->font=made;entry->key=key;
}
int __stdcall onlinePlaceEdit(char* object,HWND edit,int x,int y,int w,int h,int repaint){
 auto move=mem<BOOL(WINAPI*)(HWND,int,int,int,int,BOOL)>(0x4d0220);   // the game's own imports:
 auto metrics=mem<int(WINAPI*)(int)>(0x4d0244);                       // under cnc-ddraw this reports the game resolution
 HWND window=mem<HWND>(0x7a2ce0);
 static bool prepared=false;
 if(!prepared&&window){prepared=true;
  HMODULE user=GetModuleHandleA("user32.dll");
  auto get=(LONG(WINAPI*)(HWND,int))onlineExport(user,"GetWindowLongA");auto set=(LONG(WINAPI*)(HWND,int,LONG))onlineExport(user,"SetWindowLongA");
  if(get&&set){LONG style=get(window,GWL_STYLE);if(!(style&WS_CLIPCHILDREN))set(window,GWL_STYLE,style|WS_CLIPCHILDREN);}
  char file[MAX_PATH+16];DWORD n=GetModuleFileNameA(nullptr,file,MAX_PATH);while(n&&file[n-1]!='\\'&&file[n-1]!='/')--n;strcpy_s(file+n,sizeof(file)-n,"ddraw.ini");
  onlineLetterbox=onlineSetting(file,"maintas")?1:0;onlineInteger=onlineSetting(file,"boxing")?1:0;
 }
 WINDOWINFO info{};info.cbSize=sizeof(info);
 int gw=metrics(0),gh=metrics(1);HFONT original=mem<HFONT>((uintptr_t)object+0x24);
 int cw=0,ch=0;if(window&&GetWindowInfo(window,&info)){cw=info.rcClient.right-info.rcClient.left;ch=info.rcClient.bottom-info.rcClient.top;}
 if(gw<=0||gh<=0||cw<=0||ch<=0||(cw==gw&&ch==gh)){onlineFont(edit,original,0,1,1,1,1);return move(edit,x,y,w,h,repaint);}
 int vx,vy,vw,vh;onlineViewport(cw,ch,gw,gh,vx,vy,vw,vh);
 onlineFont(edit,original,vw*4096+vh,vw,gw,vh,gh);
 return SetWindowPos(edit,nullptr,vx+x*vw/gw,vy+y*vh/gh,w*vw/gw,h*vh/gh,SWP_NOZORDER|SWP_NOACTIVATE);
}
// 4A4EC0 pushed (edit,x,y,w,h,repaint) for MoveWindow; add the game's edit object (esi) below the return address.
__declspec(naked) void onlineEditHook(){__asm {
 pop eax
 push esi
 push eax
 jmp onlinePlaceEdit
}}
bool onlineEditBoxes(){
 if(memcmp((void*)0x4a4eb9,"\x8b\x46\x1c\x89\x4e\x04\x50",7)||memcmp((void*)0x4a4ec0,"\xff\x15\x20\x02\x4d\x00",6))return false;
 uint8_t code[6]={0xe8,0,0,0,0,0x90};mem<int32_t>((uintptr_t)code+1)=(int32_t)((uintptr_t)onlineEditHook-0x4a4ec5);return patch(0x4a4ec0,code,6);
}
// The relay replaces Winsock imports of dpwsockx.dll. Loading that DLL ahead of time would raise Windows'
// "DirectPlay is required" prompt for people who never play online, so wait until the game itself creates a
// DirectPlay object: CoCreateInstance(CLSID_DirectPlay at 4D1428) is called at 4B3CFA (through ebx, loaded at
// 4B3CE1), 4B3DF1 and 4B43DC, always before the provider opens a socket. The call sites are replaced rather
// than the import slot (4D02C4), which cnc-ddraw rewrites whenever a library is loaded.
void onlineRelayStart(){
 static bool started=false;if(started)return;started=true;
 char server[128]{},portText[16]{},directory[MAX_PATH*3]{};
 if(!GetEnvironmentVariableA("MYTH_RELAY_SERVER",server,sizeof(server))||!server[0])return;
 GetEnvironmentVariableA("MYTH_RELAY_PORT",portText,sizeof(portText));
 if(!WideCharToMultiByte(CP_ACP,0,(root+L"\\").c_str(),-1,directory,sizeof(directory),nullptr,nullptr))return;
 mmp2p_start_with(directory,server,atoi(portText),1);
}
HRESULT __stdcall onlineCreate(const GUID* clsid,void* outer,DWORD context,const GUID* iid,void** object){
 HRESULT result=mem<HRESULT(__stdcall*)(const GUID*,void*,DWORD,const GUID*,void**)>(0x4d02c4)(clsid,outer,context,iid,object);
 if(SUCCEEDED(result)&&clsid&&!memcmp(clsid,(void*)0x4d1428,16))onlineRelayStart();
 return result;
}
bool onlineRelayHooks(){
 char server[128]{};if(!GetEnvironmentVariableA("MYTH_RELAY_SERVER",server,sizeof(server))||!server[0])return false; // relay switched off
 if(memcmp((void*)0x4b3ce1,"\x8b\x1d\xc4\x02\x4d\x00",6)||memcmp((void*)0x4b3df1,"\xff\x15\xc4\x02\x4d\x00",6)||memcmp((void*)0x4b43dc,"\xff\x15\xc4\x02\x4d\x00",6))return false;
 uint8_t load[6]={0xbb,0,0,0,0,0x90};mem<uint32_t>((uintptr_t)load+1)=(uint32_t)(uintptr_t)onlineCreate; // mov ebx,onlineCreate
 if(!patch(0x4b3ce1,load,6))return false;
 for(uintptr_t site:{0x4b3df1,0x4b43dc}){uint8_t code[6]={0xe8,0,0,0,0,0x90};mem<int32_t>((uintptr_t)code+1)=(int32_t)((uintptr_t)onlineCreate-site-5);if(!patch(site,code,6))return false;}
 return true;
}
bool onlineTurnDelay(){
 if(memcmp((void*)0x4858b1,"\xba\x64\x00\x00\x00",5))return false; // mov edx,100 (floor of the worst ping)
 uint32_t none=0;return patch(0x4858b2,&none,4);
}
// Korean IDs. 004AE6E0 checks an ID/password: ASCII letters and digits, or EUC-KR Hangul syllables (the
// lead-byte tests after 004AE70E reject Hanja CA..FD and the AD/AE symbol rows). Its first test
// (test al,0x80 / jne bad) rejected every high byte, so the Hangul branch was never reached and the sign-up
// screen said "숫자, 영문만을 이용하여 아이디를 만들수 있습니다". Dropping that test lets Hangul through; the
// server stores names as EUC-KR (20 bytes = 10 Hangul).
bool onlineKoreanNames(){
 if(memcmp((void*)0x4ae6ee,"\xa8\x80\x75\x6d",4))return false;
 const uint8_t nops[4]={0x90,0x90,0x90,0x90};return patch(0x4ae6ee,nops,4);
}
// Score board after leaving an online match. The in-game menu's quit button (41E268) sends command
// 0x55 and 20 ticks later (46C6C7) calls 00472F20. Its online branch (F6F3D8 == 1) wrote the result
// (B8DD2C/B90068) and went straight to the post-game lobby screen 0x140, so a player who left never
// saw the score board. Victory and defeat reach it through state 0x1C (472770: display mode, 4397E0)
// and 0x1D (4727D0: board 439CC0, then the same online result with A6EF5C != 1 and 0x140). The
// offline branch of 00472E90 takes that route for quitting already (A6EF5C = 0, next 0x1C). Do the
// same online: the board first, the result afterwards (unchanged apart from tick 1500 itself, which
// 4727D0 counts as too short). Local screens only; nothing is sent differently.
bool onlineScoreboard(){
 if(memcmp((void*)0x472f20,"\xa1\xd8\xf3\xf6\x00\x56\xbe\x01\x00\x00\x00\x3b\xc6\x0f\x85\x5f\x01\x00\x00\x81\x3d\x50\xea\xa6\x00\xdc\x05\x00\x00\x73\x35",31))return false;
 uint8_t code[36]={0x66,0xc7,0x05,0x5c,0xef,0xa6,0x00,0x00,0x00, // mov word [A6EF5C],0
  0x66,0xc7,0x05,0x38,0xcc,0xce,0x00,0x1c,0x00,                   // mov word [CECC38],0x1C
  0x66,0xc7,0x05,0x90,0xec,0x4d,0x00,0x8c,0x00,                   // mov word [4DEC90],0x8C
  0xe8,0,0,0,0,                                                   // call 0046C8B0
  0x8b,0xc6,0x5e,0xc3};                                           // mov eax,esi / pop esi / ret
 mem<int32_t>((uintptr_t)code+28)=(int32_t)(0x46c8b0-(0x472f33+32));
 return patch(0x472f33,code,sizeof(code));
}
void installOnline(){if(playback)return;onlineAddress();onlineEditBoxes();onlineRelayHooks();onlineTurnDelay();onlineKoreanNames();onlineScoreboard();}
